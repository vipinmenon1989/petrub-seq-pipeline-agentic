"""The structured objects that components exchange.

``None`` means "not stated". It is never replaced by a default, because a
missing biological fact has to be asked for, not assumed.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class SchemaError(ValueError):
    """The input does not have the documented structure."""

    #: For programs. The message is for people.
    code = "INVALID_INPUT"


class DatasetChangedError(SchemaError):
    """The file is not the one that was inspected."""

    code = "DATASET_CHANGED"


# --- Input: what the researcher states ---------------------------------------


@dataclass(frozen=True)
class BiologicalQuestion:
    objective: Optional[str] = None
    #: Label of the perturbation of interest, as written in the dataset.
    perturbation: Optional[str] = None
    #: The cells in which the effect is studied, in the researcher's words.
    comparison_population: Optional[str] = None
    #: Kind of control: 'non_targeting' or 'other_cells'.
    control_population: Optional[str] = None
    #: Must the answer be given separately for each cell type?
    cell_type_specific: Optional[bool] = None
    #: Column that identifies the independent samples for this question.
    experimental_unit: Optional[str] = None
    #: Identifier of a capability in the registry.
    requested_analysis: Optional[str] = None


#: What a metadata column can describe.
COLUMN_ROLES = (
    *("perturbation", "cell_type", "donor", "replicate", "organoid", "organoid_pool", "batch", "lane"),
    *("sample", "guide", "condition", "induction"),
)


@dataclass(frozen=True)
class ColumnSummary:
    """Summary of one metadata column. No cell-level data reaches the agent."""

    #: What the column describes, as declared by the researcher.
    role: Optional[str] = None
    #: Number of different values.
    n_unique: Optional[int] = None
    #: Perturbed and control cells without a value.
    n_missing: Optional[int] = None
    #: The values, where they are few enough to list.
    values: Optional[Tuple[str, ...]] = None
    #: For a unit column: units that hold both perturbed and control cells.
    n_units_with_both_groups: Optional[int] = None


@dataclass(frozen=True)
class DatasetMetadata:
    name: str
    columns: Dict[str, ColumnSummary]
    raw_counts: Optional[bool] = None

    # The fields below are filled by ``confirm`` from a real file. They stay empty in a request written by hand.

    #: The inspected file.
    source: Optional[str] = None
    #: Where the confirmed raw counts are: 'X' or 'layers/<name>'.
    counts_location: Optional[str] = None
    #: Labels of the perturbation column that the researcher confirmed as non-targeting controls.
    control_labels: Optional[Tuple[str, ...]] = None
    #: The cells that the researcher wants to analyse, and how many cells of the file are outside.
    population: Optional[str] = None
    n_excluded: Optional[int] = None
    #: What the researcher has to decide before a plan is possible.
    open_questions: Tuple[str, ...] = ()
    #: What a reader of the plan has to know about the file.
    remarks: Tuple[str, ...] = ()
    #: Which program read which version of the file, and when.
    provenance: Dict[str, Any] = field(default_factory=dict)

    def with_role(self, role: str) -> List[str]:
        return [name for name, column in self.columns.items() if column.role == role]


# --- Inspection: what a file contains ------------------------------------------


@dataclass(frozen=True)
class ColumnProfile:
    """Observed facts about one metadata column. Aggregated; no cell identifiers."""

    kind: str
    n_unique: int
    n_missing: int
    #: Value -> number of cells, if there are few values.
    values: Optional[Dict[str, int]]
    #: Values that often stand for "no value", such as 'unknown'.
    placeholders: Dict[str, int]
    #: Equal for columns that divide the cells in the same way.
    grouping: str
    #: Shows later whether the column has changed.
    fingerprint: str


@dataclass(frozen=True)
class Candidate:
    """A proposal. Only the researcher can confirm it."""

    role: str
    column: str
    reason: str


@dataclass(frozen=True)
class MatrixProfile:
    location: str
    shape: Tuple[int, ...]
    storage: str
    dtype: str
    stored_values: int
    #: Only these values were read. The statements below refer to them.
    sampled_values: int
    whole_numbers: Optional[bool]
    minimum: Optional[float]
    maximum: Optional[float]

    @property
    def looks_like_counts(self) -> bool:
        """Compatible with raw counts. This is not a proof, for example for rounded values."""
        return bool(self.whole_numbers) and self.minimum is not None and self.minimum >= 0


@dataclass
class DatasetProfile:
    """What ``inspect`` found. Facts first, then proposals."""

    source: str
    size_bytes: int
    modified: str
    n_cells: int
    n_genes: int
    columns: Dict[str, ColumnProfile]
    unreadable_columns: List[str]
    var_columns: List[str]
    matrices: List[MatrixProfile]
    has_raw: bool
    embeddings: Dict[str, Optional[List[int]]]
    other_keys: Dict[str, List[str]]
    candidates: List[Candidate]
    #: Column -> label -> cells, for labels that look like controls.
    control_labels: Dict[str, Dict[str, int]] = field(default_factory=dict)
    missing: List[str] = field(default_factory=list)
    ambiguous: List[str] = field(default_factory=list)
    capabilities: Dict[str, str] = field(default_factory=dict)
    #: Program, versions, settings and time of the inspection.
    provenance: Dict[str, Any] = field(default_factory=dict)
    profile_version: int = 1
    status: str = "PROPOSALS ONLY: no role, control, unit or population is confirmed"


# --- Registry -----------------------------------------------------------------


class Availability(str, Enum):
    """State of the software. It says nothing about a particular dataset."""

    AVAILABLE = "AVAILABLE"
    RESTRICTED = "RESTRICTED"  # usable within the stated limitations
    UNSUPPORTED = "UNSUPPORTED"
    NOT_VERIFIED = "NOT_VERIFIED"


@dataclass(frozen=True)
class PipelineCapability:
    id: str
    purpose: str
    availability: Availability
    #: Configuration section and function of the pipeline that do the work.
    config_section: str
    entry_point: str
    #: Fields of BiologicalQuestion that must be stated.
    required_information: Tuple[str, ...]
    #: Column roles that the dataset must contain.
    required_columns: Tuple[str, ...]
    supported_controls: Tuple[str, ...]
    #: Whether each unit holds both groups ('paired') or only one ('blocked').
    supported_designs: Tuple[str, ...]
    #: What a result of this analysis can be called.
    evidence_level: str
    limitations: Tuple[str, ...]
    #: Pipeline settings. '$unit' and '$cell_type' stand for column names.
    settings: Dict[str, Any]
    needs_raw_counts: bool = False
    #: Independent units needed (pipeline default); 0 if no unit is used.
    min_units: int = 0
    #: Column roles accepted as the unit; empty accepts any declared column.
    unit_roles: Tuple[str, ...] = ()
    #: Capabilities that must run first: always, or for cell-type-specific questions.
    needs: Tuple[str, ...] = ()
    needs_if_cell_type_specific: Tuple[str, ...] = ()


# --- Output -------------------------------------------------------------------


class Outcome(str, Enum):
    PASSED = "PASSED"
    WARNING = "WARNING"  # the plan is possible, but the reader must know this
    MISSING = "MISSING"  # the researcher can supply it
    FAILED = "FAILED"  # the request cannot be supported as stated


@dataclass(frozen=True)
class Check:
    name: str
    outcome: Outcome
    message: str


@dataclass
class ValidationResult:
    """Preliminary feasibility. The pipeline decides definitively at run time."""

    capability: str
    checks: List[Check] = field(default_factory=list)

    def add(self, name: str, outcome: Outcome, message: str) -> None:
        self.checks.append(Check(name, outcome, message))

    def messages(self, outcome: Outcome) -> List[str]:
        return [check.message for check in self.checks if check.outcome is outcome]

    @property
    def outcome(self) -> Outcome:
        """The most serious outcome of all checks."""
        found = {check.outcome for check in self.checks}
        return next(o for o in (Outcome.FAILED, Outcome.MISSING, Outcome.WARNING, Outcome.PASSED) if o in found)


@dataclass(frozen=True)
class PlanStep:
    capability: str
    entry_point: str
    purpose: str
    evidence_level: str


@dataclass(frozen=True)
class AnalysisPlan:
    question: BiologicalQuestion
    dataset: str
    steps: Tuple[PlanStep, ...]
    experimental_unit: Optional[str]
    #: Pipeline settings this plan needs; not a complete configuration file.
    pipeline_settings: Dict[str, Any]
    limitations: Tuple[str, ...]
    #: What the agent could not check from a metadata summary.
    left_to_the_pipeline: Tuple[str, ...]
    #: Set if the inspected file holds cells outside the planned population.
    input_requirement: Optional[str] = None
    status: str = "PRELIMINARY: needs the researcher's approval; nothing has been executed"


# --- Configuration preview ----------------------------------------------------


@dataclass(frozen=True)
class RuntimeConfiguration:
    """What a run needs besides the plan. Keys are dotted pipeline settings.

    The groups keep different kinds of information apart, so that a scientific
    setting cannot arrive unnoticed among file paths.
    """

    inputs: Dict[str, Any] = field(default_factory=dict)
    outputs: Dict[str, Any] = field(default_factory=dict)
    resources: Dict[str, Any] = field(default_factory=dict)
    analysis_settings: Dict[str, Any] = field(default_factory=dict)

    def all_settings(self) -> Dict[str, Any]:
        return {**self.inputs, **self.outputs, **self.resources, **self.analysis_settings}


#: Pipeline sections that belong to each group; all others are analysis settings.
RUNTIME_SECTIONS = {
    "inputs": ("input", "metadata"),
    "outputs": ("run", "output", "report"),
    "resources": ("compute", "scaling", "storage"),
}


@dataclass
class PipelineCheck:
    """Answer of the pipeline's own configuration class."""

    status: str  # 'PASSED', 'FAILED' or 'NOT_CHECKED'
    message: str
    #: The pipeline copy that was asked. Several can be installed.
    source: Optional[str] = None
    #: Every setting, including the defaults of the pipeline.
    resolved: Optional[Dict[str, Any]] = None
    #: Stages without a switch, which run in every analysis.
    stages_always_run: Tuple[str, ...] = ()


@dataclass
class ConfigurationPreview:
    #: Six separate statements; none of them implies the next one.
    status: Dict[str, str]
    #: From the planning step, if there is no plan.
    questions: List[str] = field(default_factory=list)
    restrictions: List[str] = field(default_factory=list)
    #: Runtime information that is still needed.
    missing: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)
    #: Things the reader has to confirm.
    notices: List[str] = field(default_factory=list)
    #: Explicit settings only: who set each one, and the nested form for the pipeline.
    origin: Dict[str, str] = field(default_factory=dict)
    configuration: Optional[Dict[str, Any]] = None
    #: Enabled module -> 'plan', 'runtime configuration' or 'pipeline default'.
    modules: Dict[str, str] = field(default_factory=dict)
    stages_always_run: Tuple[str, ...] = ()
    pipeline_message: str = ""
    pipeline_source: Optional[str] = None
    limitations: Tuple[str, ...] = ()


# --- Reading JSON -------------------------------------------------------------


def _check_type(where: str, value: Any, expected: Any) -> None:
    # bool is a subclass of int in Python, so True would pass as a count.
    if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
        names = " or ".join(t.__name__ for t in (expected if isinstance(expected, tuple) else (expected,)))
        raise SchemaError(f"{where} must be of type {names}, got {value!r}")


def _read(cls: type, data: Any, where: str, types: Dict[str, Any]) -> Dict[str, Any]:
    """Reject unknown fields, so that a typing error cannot look like missing information."""
    _check_type(where, data, dict)
    unknown = sorted(set(data) - {f.name for f in fields(cls)})
    if unknown:
        raise SchemaError(f"{where} has unknown fields {unknown}; allowed: {[f.name for f in fields(cls)]}")
    stated = {}
    for name, value in data.items():
        if value is None or (isinstance(value, str) and not value.strip()):
            continue  # not stated
        _check_type(f"{where}.{name}", value, types.get(name, str))
        if types.get(name) is int and value < 0:
            raise SchemaError(f"{where}.{name} must not be negative, got {value}")
        stated[name] = value
    return stated


def read_request(data: Any) -> Tuple[BiologicalQuestion, DatasetMetadata]:
    """Build the two input objects from parsed JSON."""
    _check_type("request", data, dict)
    if set(data) != {"question", "dataset"}:
        raise SchemaError(f"request must contain exactly 'question' and 'dataset', got {sorted(data)}")

    question = _read(BiologicalQuestion, data["question"], "question", {"cell_type_specific": bool})
    types = {"columns": dict, "raw_counts": bool, "n_excluded": int, "provenance": dict}
    texts = ("control_labels", "open_questions", "remarks")
    dataset = _read(DatasetMetadata, data["dataset"], "dataset", {**types, **dict.fromkeys(texts, list)})
    for name in texts:
        if name in dataset:
            dataset[name] = tuple(str(value) for value in dataset[name])
    if "name" not in dataset or "columns" not in dataset:
        raise SchemaError("dataset must state 'name' and 'columns'")

    counts = {"n_unique": int, "n_missing": int, "n_units_with_both_groups": int, "values": list}
    columns = {}
    for name, summary in dataset["columns"].items():
        where = f"dataset.columns.{name}"
        column = _read(ColumnSummary, summary, where, counts)
        if column.get("role", COLUMN_ROLES[0]) not in COLUMN_ROLES:
            raise SchemaError(f"{where}.role must be one of {COLUMN_ROLES}, got {column['role']!r}")
        if "values" in column:
            column["values"] = tuple(str(value) for value in column["values"])
        both, total = column.get("n_units_with_both_groups"), column.get("n_unique")
        if both is not None and total is not None and both > total:
            raise SchemaError(f"{where}: {both} units with both groups, but only {total} units")
        columns[name] = ColumnSummary(**column)
    dataset["columns"] = columns
    return BiologicalQuestion(**question), DatasetMetadata(**dataset)


def read_runtime(data: Any) -> RuntimeConfiguration:
    """Build the runtime configuration from parsed JSON."""
    groups = _read(RuntimeConfiguration, data, "runtime", {f.name: dict for f in fields(RuntimeConfiguration)})
    for group, settings in groups.items():
        for key, value in settings.items():
            if value is None and group != "analysis_settings":  # there, null switches a limit off
                raise SchemaError(f"runtime.{group}: {key!r} is null; leave out what is not known")
            section = key.split(".")[0]
            expected = next((g for g, names in RUNTIME_SECTIONS.items() if section in names), "analysis_settings")
            if group != expected:
                raise SchemaError(f"runtime.{group}: {key!r} belongs in {expected!r}")
    return RuntimeConfiguration(**groups)
