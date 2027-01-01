"""Readable output of ``inspect`` and ``confirm``. Aggregates only: no cell identifiers and no long lists."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Tuple

from .confirmation import ConfirmedDataset
from .inspector import NAME_HINTS, TECHNICAL_ROLES, UNIT_ROLES, distinct, only_placeholders
from .schemas import DatasetProfile

TO_CONFIRM = (
    "the question: perturbation, control, comparison and requested analysis",
    "the experimental unit, and that its values are independent samples",
    "the role of each column that is used",
    "the labels of the control cells",
    "the cells to analyse, above all if conditions or induction states differ",
    "the matrix that holds the raw counts",
)


def sections(*items: Tuple[str, Iterable[str]]) -> List[str]:
    """Print each section that has items."""
    lines: List[str] = []
    for title, entries in items:
        if entries:
            lines += ["", f"{title}:"] + [f"  - {entry}" for entry in entries]
    return lines


def _printable(lines: Iterable[str]) -> str:
    """Names and values come from the file. Control characters could imitate lines of this program."""
    return "\n".join("".join(c if c.isprintable() else "?" for c in line) for line in lines)


def _short(items: Iterable[str], shown: int = 12, width: int = 80) -> str:
    """The JSON output has the complete list."""
    items = [item if len(item) <= width else f"{item[: width - 3]}..." for item in items]
    return ", ".join(items[:shown]) + (f", ... ({len(items)} in total)" if len(items) > shown else "")


def profile_text(profile: DatasetProfile) -> str:
    """Observed facts, then proposals, then open points."""
    lines = [f"DATASET INSPECTION: {Path(profile.source).name} (read-only)", ""]
    lines += [*_observed(profile), "", "CANDIDATES, by name or values. Nothing is confirmed."]
    for role in NAME_HINTS:
        lines += ["", f"  {role}{' (technical, not a replicate by itself)' if role in TECHNICAL_ROLES else ''}"]
        lines += _columns(profile, role) or ["    none"]
    lines += ["", "  control labels"]
    for name, labels in profile.control_labels.items():
        lines.append(f"    {name}: {_short(f'{label} ({n:,})' for label, n in labels.items())}")
    lines += [] if profile.control_labels else ["    none"]
    lines += ["", "CANDIDATE EXPERIMENTAL UNITS. Whether they are independent is not visible in the file."]
    lines += _units(profile) or ["  none"]
    return _printable(
        lines
        + sections(
            ("MISSING", profile.missing),
            ("AMBIGUOUS", profile.ambiguous),
            ("COLUMNS THAT COULD NOT BE READ", profile.unreadable_columns),
            ("PRELIMINARY CAPABILITIES, by metadata only", [f"{k}: {v}" for k, v in profile.capabilities.items()]),
            ("TO CONFIRM BY THE RESEARCHER, in a study file", TO_CONFIRM),
        )
    )


def _observed(profile: DatasetProfile) -> List[str]:
    complete = sum(not column.n_missing for column in profile.columns.values())
    layers = [m.location for m in profile.matrices if m.location.startswith("layers/")]
    facts = [
        ("Cells x genes", f"{profile.n_cells:,} x {profile.n_genes:,}"),
        ("File", f"{profile.size_bytes / 1e6:,.1f} MB, modified {profile.modified}"),
        ("Inspected", f"{profile.provenance['inspected_at']} with {profile.provenance['tool']}"),
        ("Cell columns", f"{len(profile.columns)}, of which {complete} have no missing value"),
        ("Gene columns", _short(profile.var_columns, 6) or "none"),
        ("Layers", _short(layers) or "none"),
        ("raw", "present" if profile.has_raw else "absent"),
        ("Embeddings", _short(f"{k} {v}" for k, v in profile.embeddings.items()) or "none"),
        *((part, _short(keys, 6)) for part, keys in profile.other_keys.items()),
    ]
    lines = ["OBSERVED", *(f"  {name:<16}{value}" for name, value in facts)]
    for m in profile.matrices:
        size = " x ".join(f"{n:,}" for n in m.shape)
        lines.append(f"  Matrix {m.location:<8} {size}, {m.storage}, {m.dtype}, {m.stored_values:,} stored values")
        if m.sampled_values:
            kind = "whole numbers" if m.whole_numbers else "not all whole numbers"
            lines.append(f"{'':<18}sample of {m.sampled_values:,}: {kind}, {m.minimum:g} to {m.maximum:g}")
    return lines


def _columns(profile: DatasetProfile, role: str) -> List[str]:
    lines, groups = [], distinct(profile, role)
    for names in groups[:4]:
        column = profile.columns[names[0]]
        same = f"  [same division of cells: {_short(names[1:], 5)}]" if names[1:] else ""
        lines.append(f"    {names[0]}: {column.n_unique} values, {column.n_missing:,} cells missing{same}")
        if column.values:
            lines.append(f"      {_short((f'{value} ({n:,})' for value, n in column.values.items()), 9)}")
    if len(groups) > 4:
        lines.append(f"    other divisions: {_short(names[0] for names in groups[4:])}")
    return lines


def _units(profile: DatasetProfile) -> List[str]:
    lines = []
    for role in UNIT_ROLES:
        for names in distinct(profile, role):
            column = profile.columns[names[0]]
            line = f"  {names[0]} ({role}): {column.n_unique} values, {column.n_missing:,} cells missing"
            if only_placeholders(column):
                line += f". Not usable, because it holds only {next(iter(column.placeholders))!r}"
            elif column.values:
                low, high = min(column.values.values()), max(column.values.values())
                line += f", {low:,} cells each" if low == high else f", {low:,} to {high:,} cells each"
            twins = {c.column for c in profile.candidates if c.role in UNIT_ROLES} - set(names)
            twins = sorted(name for name in twins if profile.columns[name].grouping == column.grouping)
            line += f"  [same division of cells: {_short(twins, 3)}]" if twins else ""
            lines.append(line)
    return lines


def confirmation_text(result: ConfirmedDataset) -> str:
    dataset = result.dataset
    lines = ["PLANNING REQUEST from confirmed metadata", "", f"Dataset:    {dataset.source}"]
    lines.append(f"Population: {dataset.population or 'not stated'}")
    lines += ["", "Cells:", *(f"  {name:<20}{n:,}" for name, n in result.counts.items())]
    lines += ["", "Confirmed columns, counted in the perturbed and control cells:"]
    for name, column in dataset.columns.items():
        both = column.n_units_with_both_groups
        shared = f", {both} with both groups" if both is not None else ""
        lines.append(f"  {name}: {column.role}, {column.n_unique} values{shared}, {column.n_missing:,} cells missing")
    lines += sections(
        ("Confirmed by you, but not proposed by the inspector", result.overrides),
        ("Remarks, which the plan repeats", dataset.remarks),
        ("Open questions, which stop the plan", dataset.open_questions),
    )
    return _printable(lines)
