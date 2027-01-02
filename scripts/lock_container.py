"""Write containers/requirements.lock: every package of the image, with its version and checksum.

    python scripts/lock_container.py [CONSTRAINTS]

pip asks PyPI what containers/requirements.txt needs. It reads metadata only and installs nothing. Run it with Python
3.11 on Linux x86-64, like the image. The direct packages get the versions of requirements.txt. All others keep the
version of the present lock file, or of CONSTRAINTS, for example the output of 'pip freeze' in a tested environment.
To let pip choose a new version of one of them, give a copy of the lock file without its line as CONSTRAINTS.

A new lock file is a new environment: build the image again, test it, and run the tests of the pipeline in it, as
docs/container.md explains.
"""

from __future__ import annotations

import json
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

FOLDER = Path(__file__).resolve().parents[1] / "containers"
REQUIREMENTS, LOCK = FOLDER / "requirements.txt", FOLDER / "requirements.lock"
HEADER = """\
# Every package of the image, with version and checksum. Written by scripts/lock_container.py; do not edit it.
# For Python 3.11 on Linux x86-64. The direct dependencies are in requirements.txt.
"""


def versions(text: str) -> Dict[str, str]:
    """Package -> version, for lines like 'numpy==2.4.6 --hash=...'."""
    found = re.findall(r"^([A-Za-z0-9_.-]+)==([^\s;]+)", text, re.MULTILINE)
    return {re.sub(r"[-_.]+", "-", name).lower(): version for name, version in found}


def lock_lines(report: Dict[str, Any]) -> List[str]:
    """One line for each package of a pip report. Only wheels are accepted, because the image has no compiler."""
    lines = []
    for item in report["install"]:
        source = item["download_info"]
        name = re.sub(r"[-_.]+", "-", item["metadata"]["name"]).lower()
        if not source["url"].endswith(".whl"):
            raise ValueError(f"{name} has no wheel for this platform")
        lines.append(
            f"{name}=={item['metadata']['version']} --hash=sha256:{source['archive_info']['hashes']['sha256']}"
        )
    return sorted(lines)


def main(constraints: Path) -> None:
    if (sys.version_info[:2], platform.system(), platform.machine()) != ((3, 11), "Linux", "x86_64"):
        sys.exit("Use Python 3.11 on Linux x86-64, because the checksums belong to the wheels of this platform.")
    with tempfile.TemporaryDirectory() as temporary:
        keep, report = Path(temporary) / "constraints.txt", Path(temporary) / "report.json"
        known = versions(constraints.read_text(encoding="utf-8")) if constraints.is_file() else {}
        direct = versions(REQUIREMENTS.read_text(encoding="utf-8"))  # an old version of them would be a conflict
        lines = [f"{name}=={version}\n" for name, version in known.items() if name not in direct]
        keep.write_text("".join(lines), encoding="utf-8")
        command = [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet"]
        command += ["--only-binary", ":all:", "--report", str(report), "-r", str(REQUIREMENTS), "-c", str(keep)]
        if subprocess.run(command).returncode:
            sys.exit("pip found no suitable versions, see above. The lock file was not changed.")
        lines = lock_lines(json.loads(report.read_text(encoding="utf-8")))
    LOCK.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {LOCK.name} with {len(lines)} packages. Build and test the image again.")


if __name__ == "__main__":
    if len(sys.argv) > 2 or sys.argv[1:2] in (["-h"], ["--help"]):
        sys.exit(__doc__)
    main(Path(sys.argv[1]) if len(sys.argv) == 2 else LOCK)
