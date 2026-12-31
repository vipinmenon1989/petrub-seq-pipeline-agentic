"""Turns a validated request into pipeline steps. Chooses nothing on its own."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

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
    settings: Dict[str, Any] = {}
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
        left_to_the_pipeline=LEFT_TO_THE_PIPELINE,
    )
