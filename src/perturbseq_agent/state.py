"""The state of one request, and the only transitions it may make."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple

from .schemas import AnalysisPlan, ValidationResult


class State(str, Enum):
    INITIALIZED = "INITIALIZED"
    VALIDATING = "VALIDATING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    BLOCKED = "BLOCKED"
    PLAN_READY = "PLAN_READY"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"


#: There is no state after AWAITING_APPROVAL, so nothing can be executed.
TRANSITIONS: Dict[State, Tuple[State, ...]] = {
    State.INITIALIZED: (State.VALIDATING,),
    State.VALIDATING: (State.NEEDS_CLARIFICATION, State.BLOCKED, State.PLAN_READY),
    State.PLAN_READY: (State.AWAITING_APPROVAL,),
    State.NEEDS_CLARIFICATION: (),
    State.BLOCKED: (),
    State.AWAITING_APPROVAL: (),
}


@dataclass(frozen=True)
class Transition:
    source: State
    target: State
    reason: str


@dataclass
class WorkflowState:
    current: State = State.INITIALIZED
    history: List[Transition] = field(default_factory=list)
    #: One result per pipeline module that the request needs.
    validations: List[ValidationResult] = field(default_factory=list)
    questions: List[str] = field(default_factory=list)
    restrictions: List[str] = field(default_factory=list)
    #: Analyses that were not requested but passed the preliminary checks.
    other_possible_analyses: List[str] = field(default_factory=list)
    plan: Optional[AnalysisPlan] = None

    def move_to(self, target: State, reason: str) -> None:
        if target not in TRANSITIONS[self.current]:
            raise ValueError(f"transition {self.current.value} -> {target.value} is not allowed")
        self.history.append(Transition(self.current, target, reason))
        self.current = target
