"""Compare the result tables of two runs of the pipeline, for example with and without the agent.

    python scripts/compare_outputs.py OUTPUT_A OUTPUT_B [TOLERANCE]

It compares every table in 'tables', with the state of each stage, and the resolved configuration. Times, memory and
places of files differ between any two runs and are left out; figures, reports and .h5ad files too. TOLERANCE is the
largest relative difference between two numbers that still counts as equal, by default 1e-6, because other processors
can round differently. A difference is a reason to look for its cause. It does not say which run is right.
"""

from __future__ import annotations

import csv
import math
import re
import sys
from pathlib import Path
from typing import Iterator, List, NamedTuple, Optional

#: Columns, rows and settings that describe the computer or the place of a run, not its result.
MEASURED = {
    *("seconds", "elapsed_seconds", "runtime_seconds", "reads_per_second"),
    *("peak_rss_mb", "peak_memory_mb", "gpu_peak_memory_mb"),
}
PLACES = ("outdir:", "h5ad:")
#: A complete value that is the path of a file, such as 'results/report.html'. '800/900' is not one.
FILE = re.compile(r"\S*/([\w.-]+\.[A-Za-z]\w*)")
IDENTICAL, CLOSE, DIFFERENT, MISSING = "IDENTICAL", "WITHIN TOLERANCE", "DIFFERENT", "ONLY IN ONE RUN"


class Finding(NamedTuple):
    name: str
    verdict: str
    detail: str = ""


def _distance(first: str, second: str) -> Optional[float]:
    """Relative difference of two numbers, 0 for the same file in two places, or None for other values."""
    files = [FILE.fullmatch(value) for value in (first, second)]
    if all(files) and files[0][1] == files[1][1]:
        return 0.0
    try:
        a, b = float(first), float(second)
    except ValueError:
        return None
    if a == b:  # also 0.0 and -0.0
        return 0.0
    return abs(a - b) / max(abs(a), abs(b)) if math.isfinite(a) and math.isfinite(b) else None


def _rows(path: Path) -> List[List[str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.reader(file, delimiter="\t" if path.suffix == ".tsv" else ","))


def _compare_table(name: str, first: Path, second: Path, tolerance: float) -> Finding:
    a, b = _rows(first), _rows(second)
    if a[:1] != b[:1]:
        return Finding(name, DIFFERENT, "the columns differ")
    if len(a) != len(b):
        return Finding(name, DIFFERENT, f"{len(a) - 1} and {len(b) - 1} rows")
    largest, changed = 0.0, {}
    for row_a, row_b in zip(a[1:], b[1:]):
        if row_a[:1] == row_b[:1] and MEASURED.intersection(row_a[:1]):
            continue  # in some tables, each row is one measurement
        for column, x, y in zip(a[0], row_a, row_b):
            if x == y or column in MEASURED:
                continue
            distance = _distance(x, y)
            if distance is None or distance > tolerance:
                changed[column] = changed.get(column, 0) + 1
            else:
                largest = max(largest, distance)
    if changed:
        return Finding(name, DIFFERENT, ", ".join(f"{column}: {count} values" for column, count in changed.items()))
    return Finding(name, CLOSE, f"largest relative difference {largest:.1e}") if largest else Finding(name, IDENTICAL)


def _settings(path: Path) -> List[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line for line in lines if not line.strip().startswith(PLACES)]


def compare(first: Path, second: Path, tolerance: float = 1e-6) -> Iterator[Finding]:
    """One finding for the configuration and for each table."""
    name = "logs/resolved_config.yaml"
    a, b = (_settings(folder / name) for folder in (first, second))
    other = sorted(set(a) ^ set(b))
    yield Finding(name, DIFFERENT, "; ".join(line.strip() for line in other)) if a != b else Finding(name, IDENTICAL)
    tables = [{path.name for path in (folder / "tables").glob("*.[ct]sv")} for folder in (first, second)]
    for table in sorted(tables[0] | tables[1]):
        if table not in tables[0] or table not in tables[1]:
            yield Finding(f"tables/{table}", MISSING, "A" if table in tables[0] else "B")
        else:
            yield _compare_table(f"tables/{table}", *(f / "tables" / table for f in (first, second)), tolerance)


def main(first: Path, second: Path, tolerance: float) -> int:
    findings = list(compare(first, second, tolerance))
    for finding in findings:
        print(f"{finding.verdict:<17} {finding.name}  {finding.detail}".rstrip())
    wrong = [finding for finding in findings if finding.verdict in (DIFFERENT, MISSING)]
    print(f"\n{len(findings) - len(wrong)} of {len(findings)} agree. Places, times and memory were not compared.")
    if len(findings) < 2:
        print("No table was found, so no result was compared.")
    return 1 if wrong or len(findings) < 2 else 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) == 4 else 1e-6))
