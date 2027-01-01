"""Turns a validated request into pipeline steps. Chooses nothing on its own."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .schemas import AnalysisPlan, BiologicalQuestion, DatasetMetadata, Outcome
from .schemas import PipelineCapability, PlanStep, ValidationResult

LEFT_TO_THE_PIPELINE = (
    "Number of cells per perturbation, unit and cell type",
    "Confounding of the perturbation with batch, lane or unit",
    "Statistical power",
    "Agreement between the metadata summary and the actual file",
)


def modules_for(
    requested: PipelineCapability, question: BiologicalQuestion, registry: Mapping[str, PipelineCapability]
) -> List[PipelineCapability]:
    """The requested capability, preceded by those it depends on. Nothing else is added."""
    needed = list(requested.needs)
    if question.cell_type_specific:
        needed += [name for name in requested.needs_if_cell_type_specific if name not in needed]
    return [registry[name] for name in needed] + [requested]


def _input_settings(dataset: DatasetMetadata) -> Dict[str, Any]:
    """Hand the confirmed mapping of an inspected file to the pipeline, which would otherwise use its own defaults."""
    if not dataset.source:
        return {}
    settings: Dict[str, Any] = {
        "input.mode": "h5ad",
        "input.guide_obs_column": dataset.with_role("perturbation")[0],
        # Use each label as it is. By default, the pipeline cuts labels at '_', '-' and '.'.
        "guides.target_regex": "^(.*)$",
    }
    if not dataset.n_excluded:
        settings["input.h5ad"] = dataset.source
    if dataset.counts_location:
        layer = dataset.counts_location.partition("/")[2]
        settings["input.counts_layer"] = layer or None  # None means X
    if dataset.control_labels:
        settings["guides.ntc_patterns"] = [f"^{re.escape(label)}$" for label in dataset.control_labels]
    return settings


def _input_requirement(dataset: DatasetMetadata) -> Optional[str]:
    if not dataset.n_excluded:
        return None
    return (
        f"Input data: {dataset.source} also holds {dataset.n_excluded:,} cells outside the population "
        f"{dataset.population!r}. Create a file with only this population, inspect it and plan again."
    )


def build_plan(
    question: BiologicalQuestion,
    dataset: DatasetMetadata,
    modules: Sequence[PipelineCapability],
    validations: Sequence[ValidationResult],
) -> AnalysisPlan:
    """Build the plan. Refuses if any check is still missing or failed."""
    if any(v.outcome in (Outcome.MISSING, Outcome.FAILED) for v in validations):
        raise ValueError("a plan needs a request without missing or failed checks")

    unit = question.experimental_unit if any(m.min_units for m in modules) else None
    columns = {"$unit": unit, "$cell_type": next(iter(dataset.with_role("cell_type")), None)}
    settings = _input_settings(dataset)
    limitations: List[str] = []
    for module, validation in zip(modules, validations):
        for key, value in module.settings.items():
            settings[key] = columns[value] if value in ("$unit", "$cell_type") else value
        warnings = [c.message for c in validation.checks if c.outcome is Outcome.WARNING and c.name != "availability"]
        limitations += [text for text in (*module.limitations, *warnings) if text not in limitations]
    if "cell_type.enabled" in settings:
        settings["cell_type.control"] = {"non_targeting": "ntc", "other_cells": "other"}[question.control_population]

    return AnalysisPlan(
        question=question,
        dataset=dataset.name,
        steps=tuple(PlanStep(m.id, m.entry_point, m.purpose, m.evidence_level) for m in modules),
        experimental_unit=unit,
        pipeline_settings=settings,
        limitations=tuple(limitations),
        left_to_the_pipeline=LEFT_TO_THE_PIPELINE[:-1] if dataset.source else LEFT_TO_THE_PIPELINE,
        input_requirement=_input_requirement(dataset),
    )
