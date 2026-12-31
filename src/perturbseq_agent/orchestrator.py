"""Takes one request from question to plan, and stops before execution."""

from __future__ import annotations

from typing import Dict, List, Mapping

from .capabilities import CAPABILITIES
from .planner import build_plan, modules_for
from .schemas import BiologicalQuestion, DatasetMetadata, Outcome, PipelineCapability
from .state import State, WorkflowState
from .validation import validate


def run(
    question: BiologicalQuestion,
    dataset: DatasetMetadata,
    registry: Mapping[str, PipelineCapability] = CAPABILITIES,
) -> WorkflowState:
    """Validate the request, then ask, refuse or plan."""
    workflow = WorkflowState()
    workflow.move_to(State.VALIDATING, "request received")

    if question.requested_analysis is None:
        workflow.questions = [f"Which analysis is requested? Available: {sorted(registry)}."]
        workflow.move_to(State.NEEDS_CLARIFICATION, "no analysis was requested")
        return workflow
    if question.requested_analysis not in registry:
        workflow.restrictions = [
            f"{question.requested_analysis!r} is not in the capability registry. Available: {sorted(registry)}."
        ]
        workflow.move_to(State.BLOCKED, "the requested capability does not exist")
        return workflow

    modules = modules_for(registry[question.requested_analysis], question, registry)
    workflow.validations = [validate(module, question, dataset) for module in modules]
    workflow.restrictions = _messages(workflow, Outcome.FAILED)
    workflow.questions = _messages(workflow, Outcome.MISSING)

    if workflow.restrictions or workflow.questions:
        workflow.other_possible_analyses = _other_analyses(question, dataset, registry)
    if workflow.restrictions:
        workflow.move_to(State.BLOCKED, "the request cannot be supported as stated")
    elif workflow.questions:
        workflow.move_to(State.NEEDS_CLARIFICATION, "information is missing")
    else:
        workflow.plan = build_plan(question, dataset, modules, workflow.validations)
        workflow.move_to(State.PLAN_READY, "all preliminary checks passed")
        workflow.move_to(State.AWAITING_APPROVAL, "the researcher decides whether the plan is run")
    return workflow


def _messages(workflow: WorkflowState, outcome: Outcome) -> List[str]:
    """Messages of all modules, each one once."""
    return list(dict.fromkeys(m for v in workflow.validations for m in v.messages(outcome)))


def _other_analyses(
    question: BiologicalQuestion, dataset: DatasetMetadata, registry: Mapping[str, PipelineCapability]
) -> List[str]:
    """Name alternatives without planning them: another analysis answers another question."""
    found: Dict[str, str] = {}
    for capability in registry.values():
        if capability.id == question.requested_analysis:
            continue
        results = [validate(module, question, dataset) for module in modules_for(capability, question, registry)]
        if all(r.outcome in (Outcome.PASSED, Outcome.WARNING) for r in results):
            found[capability.id] = f"{capability.id} ({capability.evidence_level}): {capability.purpose}"
    return list(found.values())
