"""Deterministic checks of a request against the registry.

The rules for experimental units:

* the declared unit is used exactly, and no other column ever replaces it;
* without a declared unit the researcher is asked, and lanes are not suggested;
* incomplete identifiers stop the analysis, and no cells are dropped;
* several lanes of one donor are one donor.
"""

from __future__ import annotations

from .schemas import Availability, BiologicalQuestion, ColumnSummary, DatasetMetadata
from .schemas import Outcome, PipelineCapability, ValidationResult

PASSED, WARNING, MISSING, FAILED = Outcome.PASSED, Outcome.WARNING, Outcome.MISSING, Outcome.FAILED

_REQUESTS = {
    "objective": "State the research objective.",
    "perturbation": "Which perturbation should be studied?",
    "comparison_population": "In which cells should the effect be studied?",
    "control_population": "Which cells are the controls: 'non_targeting' or 'other_cells'?",
    "cell_type_specific": "Should the answer be given for each cell type separately (true) or for all cells (false)?",
}


def validate(
    capability: PipelineCapability, question: BiologicalQuestion, dataset: DatasetMetadata
) -> ValidationResult:
    """Check whether ``capability`` could answer ``question`` with ``dataset``."""
    result = ValidationResult(capability.id)
    _check_availability(result, capability)
    _check_information(result, capability, question)
    _check_columns(result, capability, question, dataset)
    _check_confirmation(result, dataset)
    if capability.min_units:
        _check_unit(result, capability, question, dataset)
    return result


def _check_availability(result: ValidationResult, capability: PipelineCapability) -> None:
    state = capability.availability
    if state is Availability.AVAILABLE:
        result.add("availability", PASSED, f"{capability.id} is available in the pipeline.")
    elif state is Availability.RESTRICTED:
        result.add("availability", WARNING, f"{capability.id} is available with restrictions; see the limitations.")
    else:
        result.add("availability", FAILED, f"{capability.id} cannot be planned: its state is {state.value}.")


def _check_information(result: ValidationResult, capability: PipelineCapability, question: BiologicalQuestion) -> None:
    for name in capability.required_information:
        if name == "experimental_unit":
            continue  # has its own check
        if getattr(question, name) is None:
            result.add(name, MISSING, _REQUESTS[name])
        else:
            result.add(name, PASSED, f"{name} is stated.")
    control = question.control_population
    if control is not None and control not in capability.supported_controls:
        result.add(
            "control_population",
            FAILED,
            f"{capability.id} supports the controls {list(capability.supported_controls)}, not {control!r}. "
            "The control is not replaced automatically.",
        )


def _check_columns(
    result: ValidationResult, capability: PipelineCapability, question: BiologicalQuestion, dataset: DatasetMetadata
) -> None:
    for role in capability.required_columns:
        found = dataset.with_role(role)
        if len(found) == 1:
            result.add(f"{role}_column", PASSED, f"Column {found[0]!r} holds the {role} labels.")
        elif found:
            result.add(f"{role}_column", MISSING, f"Several columns hold {role} labels: {found}. Which one applies?")
        else:
            result.add(f"{role}_column", MISSING, f"No column is described as {role!r}. Which column holds it?")
        for name in found:
            values = dataset.columns[name].values
            wanted = question.perturbation
            if role == "perturbation" and wanted and values is not None and wanted not in values:
                result.add(
                    "perturbation_label", MISSING, f"{wanted!r} is not a value of column {name!r}: {list(values)}."
                )
    if capability.needs_raw_counts:
        if dataset.raw_counts is None:
            result.add("raw_counts", MISSING, "Does the dataset contain raw counts? Pseudobulk needs them.")
        elif dataset.raw_counts:
            result.add("raw_counts", PASSED, "Raw counts are stated to be present.")
        else:
            result.add("raw_counts", FAILED, "Pseudobulk needs raw counts, and the dataset has none.")


def _check_confirmation(result: ValidationResult, dataset: DatasetMetadata) -> None:
    """Points from an inspected file. A request written by hand has none."""
    for text in dataset.open_questions:
        result.add("dataset_confirmation", MISSING, text)
    for text in dataset.remarks:
        result.add("dataset_remark", WARNING, text)
    if dataset.n_excluded:
        result.add(
            "population",
            WARNING,
            f"The plan is for the population ({dataset.population}). {dataset.n_excluded:,} cells of the file are "
            "outside, and the pipeline has no setting to leave them out.",
        )


def _check_unit(
    result: ValidationResult, capability: PipelineCapability, question: BiologicalQuestion, dataset: DatasetMetadata
) -> None:
    """Each finding ends the check, because the later ones would have no meaning."""
    name = question.experimental_unit
    if name is None:
        result.add(
            "experimental_unit",
            MISSING,
            "Which column identifies the independent experimental units? No unit is assumed, and sequencing lanes "
            "are not used automatically because they can be technical repeats of one sample.",
        )
        return
    if name not in dataset.columns and dataset.source:
        result.add(
            "experimental_unit",
            MISSING,
            f"The declared unit {name!r} is not among the confirmed columns {sorted(dataset.columns)}. Confirm its "
            "role; no other column is used instead.",
        )
        return
    if name not in dataset.columns:
        result.add(
            "experimental_unit",
            MISSING,
            f"The declared unit {name!r} is not a column of the dataset. Correct the name or add the column; "
            f"no other column is used instead. Available: {sorted(dataset.columns)}.",
        )
        return
    column = dataset.columns[name]
    if capability.unit_roles and column.role not in capability.unit_roles:
        result.add(
            "experimental_unit",
            MISSING,
            f"{capability.id} works with units of type {list(capability.unit_roles)}, but {name!r} is described as "
            f"{column.role!r}. Which column identifies such units?",
        )
        return
    if column.n_missing is None:
        result.add("unit_identifiers", MISSING, f"Is {name!r} complete? State how many cells have no value.")
        return
    if column.n_missing:
        result.add(
            "unit_identifiers",
            MISSING,
            f"{column.n_missing:,} cells have no value in {name!r}. Provide complete metadata; no cells are dropped "
            "and no other column is used instead.",
        )
        return
    result.add("unit_identifiers", PASSED, f"Every analysed cell has a value in {name!r}.")
    if column.role == "lane":
        result.add(
            "experimental_unit",
            WARNING,
            f"{name!r} is a sequencing lane. It is used as declared, but the result shows consistency across lanes, "
            "not biological replication, unless each lane holds an independent sample.",
        )
    if column.role == "organoid_pool" and not capability.unit_roles:
        result.add(
            "experimental_unit",
            WARNING,
            f"The units are organoid pools ({name!r}). The result describes pools and does not show reproducibility "
            "across donors or single organoids.",
        )
    _check_replication(result, capability, name, column)


def _check_replication(
    result: ValidationResult, capability: PipelineCapability, name: str, column: ColumnSummary
) -> None:
    needed = capability.min_units
    if column.n_unique is None:
        result.add("replication", MISSING, f"How many different units does {name!r} contain?")
        return
    if column.n_unique < needed:
        result.add(
            "replication",
            FAILED,
            f"{name!r} has {column.n_unique} independent unit(s); {capability.id} needs at least {needed}. "
            "More lanes or more cells of the same unit do not add replication. This is not evidence of no effect.",
        )
        return
    both = column.n_units_with_both_groups
    if both is None:
        result.add(
            "replication",
            WARNING,
            f"{name!r} has {column.n_unique} units. How many of them hold both perturbed and control cells is not "
            "stated, so the pipeline has to establish it.",
        )
    elif both >= needed:
        result.add("replication", PASSED, f"{both} of {column.n_unique} units hold both perturbed and control cells.")
    elif both == 0 and "blocked" not in capability.supported_designs:
        result.add(
            "design", FAILED, f"No unit holds both groups. {capability.id} is not verified for such blocked designs."
        )
    else:
        result.add(
            "replication", FAILED, f"Only {both} unit(s) hold both perturbed and control cells; {needed} are needed."
        )
