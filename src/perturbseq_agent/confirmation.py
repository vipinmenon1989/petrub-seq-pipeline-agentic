"""Turns the researcher's confirmed mapping and an inspected file into an ordinary planning request.

The researcher writes a study file:

    {"question": {...},
     "confirmed": {"columns": {"target_gene": "perturbation", "pool_id": "organoid_pool"},
                   "control_labels": ["non-targeting"],
                   "raw_counts": "X",
                   "population": "all_cells"}}

Proposals of the inspector are never filled in here. What is left out becomes a question of the planner.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from .inspector import MAX_LISTED, Column, open_dataset, read_column
from .schemas import COLUMN_ROLES, BiologicalQuestion, ColumnSummary, DatasetChangedError, DatasetMetadata, SchemaError
from .schemas import _check_type, _read, read_request

ALL_CELLS = "all_cells"


@dataclass(frozen=True)
class Confirmation:
    """What the researcher decided about the file. None means "not decided"."""

    #: Column -> role.
    columns: Dict[str, str] = field(default_factory=dict)
    control_labels: Optional[Tuple[str, ...]] = None
    #: 'X', 'layers/<name>', or False if the file has no raw counts.
    raw_counts: Union[str, bool, None] = None
    #: 'all_cells', or column -> values of the cells to analyse.
    population: Union[str, Dict[str, List[str]], None] = None


def read_study(data: Any) -> Tuple[BiologicalQuestion, Confirmation]:
    """Build the question and the confirmed mapping from parsed JSON."""
    _check_type("study", data, dict)
    if set(data) != {"question", "confirmed"}:
        raise SchemaError(f"a study must contain exactly 'question' and 'confirmed', got {sorted(data)}")
    question, _ = read_request({"question": data["question"], "dataset": {"name": "study", "columns": {}}})
    types = {"columns": dict, "control_labels": list, "raw_counts": (str, bool), "population": (str, dict)}
    stated = _read(Confirmation, data["confirmed"], "confirmed", types)
    for column, role in stated.get("columns", {}).items():
        if role not in COLUMN_ROLES:
            raise SchemaError(f"confirmed.columns.{column} must be one of {COLUMN_ROLES}, got {role!r}")
    if "control_labels" in stated:
        stated["control_labels"] = tuple(str(label) for label in stated["control_labels"])
    if stated.get("raw_counts") is True:
        raise SchemaError("confirmed.raw_counts must name the matrix, for example 'X' or 'layers/counts'")
    population = stated.get("population")
    if isinstance(population, str) and population != ALL_CELLS:
        raise SchemaError(f"confirmed.population must be {ALL_CELLS!r} or a column with its values, got {population!r}")
    if isinstance(population, dict):
        for column, values in population.items():
            _check_type(f"confirmed.population.{column}", values, list)
        stated["population"] = {column: [str(value) for value in values] for column, values in population.items()}
    return question, Confirmation(**stated)


def read_profile(data: Any) -> Dict[str, Any]:
    """The profile as written by ``inspect --export``."""
    _check_type("profile", data, dict)
    absent = {"source", "columns", "candidates", "matrices", "n_cells", "size_bytes", "modified", "provenance"} - set(
        data
    )
    if absent:
        raise SchemaError(f"this is not a profile from 'inspect': {sorted(absent)} is missing")
    return data


@dataclass(frozen=True)
class ConfirmedDataset:
    question: BiologicalQuestion
    dataset: DatasetMetadata
    #: Cells per group, for the reader.
    counts: Dict[str, int]
    #: Confirmed columns that the inspector had not proposed for this role.
    overrides: Tuple[str, ...]

    def as_request(self) -> Dict[str, Any]:
        """The request format that ``plan`` and ``preview`` already read."""
        return {"question": asdict(self.question), "dataset": asdict(self.dataset)}


def confirm(
    question: BiologicalQuestion, confirmed: Confirmation, profile: Mapping[str, Any], source: Optional[Path] = None
) -> ConfirmedDataset:
    """Count the cells of the confirmed groups in the file. Reads only the columns that are needed."""
    population = confirmed.population if isinstance(confirmed.population, dict) else {}
    path = Path(source or profile["source"])
    asked: List[str] = []
    remarks: List[str] = []
    states = [] if population else _state_columns(profile)
    with open_dataset(path) as file:
        columns = {
            name: _unchanged(file, name, profile)
            for name in dict.fromkeys([*confirmed.columns, *population, *(names[0] for names in states)])
        }
    import numpy as np  # after open_dataset, which reports missing packages

    inside = np.ones(profile["n_cells"], dtype=bool)
    for name, values in population.items():
        inside &= np.isin(columns[name].codes, _positions(columns[name], name, values))

    labels = [name for name, role in confirmed.columns.items() if role == "perturbation"]
    treated = control = np.zeros_like(inside)
    if len(labels) == 1:
        column = columns[labels[0]]
        controls = _positions(column, labels[0], confirmed.control_labels or ())
        chosen = column.labels.index(question.perturbation) if question.perturbation in column.labels else None
        if chosen in controls:
            raise SchemaError(f"{question.perturbation!r} is the perturbation and a confirmed control at the same time")
        if chosen is not None:
            treated = inside & (column.codes == chosen)
        if question.control_population == "non_targeting":
            control = inside & np.isin(column.codes, controls)
            if not controls:
                hint = _hint(profile, labels[0])
                asked.append(f"Which labels of {labels[0]!r} are the non-targeting controls? {hint}")
        elif question.control_population == "other_cells":
            control = inside & (column.codes >= 0) & ~treated
    compared = (treated | control) if treated.any() and control.any() else inside
    both_known = compared is not inside

    summaries = {}
    for name, role in confirmed.columns.items():
        column = columns[name]
        # All labels of the file are needed to find the perturbation. Everything else describes the compared cells.
        used = np.unique(column.codes[(inside if role == "perturbation" else compared) & (column.codes >= 0)])
        shared = None
        if both_known and role not in ("perturbation", "guide"):
            shared = len(set(column.codes[treated].tolist()) & set(column.codes[control].tolist()) - {-1})
        summaries[name] = ColumnSummary(
            role=role,
            n_unique=len(used),
            n_missing=int((column.codes[compared] < 0).sum()),
            values=tuple(column.labels[i] for i in used) if len(used) <= MAX_LISTED or role == "perturbation" else None,
            n_units_with_both_groups=shared,
        )

    unit = question.experimental_unit
    if unit in summaries:
        for value in profile["columns"][unit]["placeholders"]:
            n = int((compared & (columns[unit].codes == columns[unit].labels.index(value))).sum())
            if n:
                asked.append(f"{n:,} cells have the value {value!r} in the unit {unit!r}. Is this really a unit?")
    differences = []
    for names in states:
        column = columns[names[0]]
        groups = {column.labels[i]: int((column.codes[compared] == i).sum()) for i in np.unique(column.codes[compared])}
        if len(groups) > 1:
            differences.append(f"{' = '.join(map(repr, names))}: {groups}")
    if differences and confirmed.population is None:
        asked.append(
            f"The cells to compare differ in {'; and in '.join(differences)}. Should all of them be analysed? "
            f"State 'population': {ALL_CELLS!r}, or a column with the values to keep."
        )
    elif differences:
        remarks.append(f"All cells were chosen, although the compared cells differ in {'; and in '.join(differences)}.")
    cell_types = [name for name, role in confirmed.columns.items() if role == "cell_type"]
    if both_known and unit in summaries and question.cell_type_specific and len(cell_types) == 1:
        remarks.append(_cells_per_group(columns[unit], columns[cell_types[0]], treated, compared, unit, cell_types[0]))
    counts_location, raw_counts = _counts(confirmed.raw_counts, profile, asked)
    now = path.stat()
    modified = datetime.fromtimestamp(now.st_mtime, timezone.utc).isoformat(timespec="seconds")
    if (now.st_size, modified) != (profile["size_bytes"], profile["modified"]):
        remarks.append(
            "The file was copied or changed after the inspection. The confirmed columns are the same; the matrices "
            "were not compared."
        )
    dataset = DatasetMetadata(
        name=path.stem,
        columns=summaries,
        raw_counts=raw_counts,
        source=str(path.resolve()),
        counts_location=counts_location,
        control_labels=confirmed.control_labels,
        population="; ".join(f"{name}: {', '.join(map(repr, values))}" for name, values in population.items())
        or confirmed.population
        or None,
        n_excluded=int((~inside).sum()),
        open_questions=tuple(asked),
        remarks=tuple(remarks),
        provenance={
            **{name: profile["provenance"].get(name) for name in ("tool", "h5py", "inspected_at")},
            "confirmed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "size_bytes": now.st_size,
            "modified": modified,
        },
    )
    proposed = {(candidate["column"], candidate["role"]) for candidate in profile["candidates"]}
    return ConfirmedDataset(
        question,
        dataset,
        {
            "in the file": profile["n_cells"],
            "in the population": int(inside.sum()),
            "perturbed": int(treated.sum()),
            "control": int(control.sum()),
        },
        tuple(f"{name} as {role}" for name, role in confirmed.columns.items() if (name, role) not in proposed),
    )


def _cells_per_group(unit: Column, cell_type: Column, treated: Any, compared: Any, *names: str) -> str:
    """A count, not a judgement: the pipeline decides whether it is enough."""
    import numpy as np

    known = (unit.codes >= 0) & (cell_type.codes >= 0)
    groups = unit.codes * len(cell_type.labels) + cell_type.codes
    found = np.unique(groups[compared & known])
    sizes = np.array([int((groups[treated & known] == group).sum()) for group in found])
    return (
        f"Perturbed cells per {names[0]!r} and {names[1]!r}: median {np.median(sizes):g}, maximum {sizes.max()}, in "
        f"{len(sizes)} combinations. The pipeline decides which of them have enough cells."
    )


def _unchanged(file: Any, name: str, profile: Mapping[str, Any]) -> Column:
    """The column, if it is still the one that was inspected."""
    if name not in profile["columns"]:
        raise SchemaError(f"{name!r} is not a column of the inspected file. Available: {sorted(profile['columns'])}")
    column = read_column(file, name) if name in file["obs"] else None
    if column is None or column.fingerprint() != profile["columns"][name]["fingerprint"]:
        raise DatasetChangedError(f"column {name!r} differs from the inspected file. Inspect the file again.")
    return column


def _positions(column: Column, name: str, values: Any) -> List[int]:
    unknown = [value for value in values if value not in column.labels]
    if unknown:
        few = column.labels if len(column.labels) <= MAX_LISTED else f"{len(column.labels):,} labels"
        raise SchemaError(f"{unknown} not found in column {name!r}. Its values: {few}")
    return [column.labels.index(value) for value in values]


def _hint(profile: Mapping[str, Any], column: str) -> str:
    found = profile.get("control_labels", {}).get(column)
    return f"Candidates by name: {found}." if found else "No label looks like a control."


def _state_columns(profile: Mapping[str, Any]) -> List[List[str]]:
    """Columns that can say in which state the cells were, for example before and after induction."""
    groups: Dict[str, List[str]] = {}
    for candidate in profile["candidates"]:
        if candidate["role"] in ("condition", "induction"):
            column = profile["columns"][candidate["column"]]
            if column["values"] and column["n_unique"] > 1:
                groups.setdefault(column["grouping"], []).append(candidate["column"])
    return list(groups.values())


def _counts(
    location: Union[str, bool, None], profile: Mapping[str, Any], asked: List[str]
) -> Tuple[Optional[str], Optional[bool]]:
    """Check the confirmed count matrix against the sampled values and against what the pipeline can read."""
    if not location:
        return None, location
    matrices = {matrix["location"]: matrix for matrix in profile["matrices"]}
    if location not in matrices:
        raise SchemaError(f"confirmed.raw_counts: {location!r} is not a matrix of the file: {sorted(matrices)}")
    matrix = matrices[location]
    if not matrix["whole_numbers"] or matrix["minimum"] < 0:
        asked.append(f"{location!r} holds values that cannot be raw counts (not whole, or negative). Where are they?")
    if location == "raw/X":
        asked.append("The pipeline cannot read counts from 'raw/X'. Can you provide a file with them as a layer?")
    if location == "X" and "layers/counts" in matrices:
        asked.append(
            "You confirmed 'X' as raw counts, but the pipeline prefers the existing layer 'counts'. Which one is right?"
        )
    return location, True
