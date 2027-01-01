"""The record of one study: what the researcher asked, what was proposed, and what the researcher decided.

Each step takes a record and returns a new one. Nothing is printed, asked or saved here, so that the command line, a
skill and a later MCP server can use the same functions:

    record = start_study("I want to ...", {"fields": {...}}, profile, "profile.json")
    record = propose(record, {"fields": {...}, "questions": [...]}, profile)
    record = confirm_decisions(record, {"message": "Yes, ...", "accept": ["perturbation"]}, profile)
    request = planning_request(record, profile)      # the input of ``plan`` and ``preview``

A proposal never becomes a decision without a later answer of the researcher. A program cannot know who wrote this
answer. It is stored next to the decision, so that the researcher can check it.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import __version__
from .capabilities import CAPABILITIES
from .confirmation import ConfirmedDataset, confirm, read_profile, read_study
from .inspector import UNIT_ROLES
from .intent import FIELDS, STATED, IntentError, Issue, check_value, columns_of, is_field, needs_file
from .intent import study_of, validate_intent
from .orchestrator import run
from .schemas import ColumnSummary, DatasetChangedError, DatasetMetadata, Outcome, SchemaError, ValidationResult
from .schemas import _check_type, _read
from .validation import _check_replication

#: How an answer reached the program. The first is JSON that somebody wrote, perhaps an assistant. The other two come
#: from a question that the program itself put to the person.
WRITTEN, MCP_FORM, TERMINAL = "written answer", "form of the MCP client", "terminal"
DIRECT = (MCP_FORM, TERMINAL)

#: Free text that depends on another field. After a change, a program cannot see whether the text is still right.
#: Everything else is compared again with the file and the rules, so it does not have to be confirmed again.
TEXT_DEPENDS_ON = {
    "population": ("comparison_population",),
    "perturbation": ("objective", "comparison_population"),
    "replication_across": ("objective",),
}


class StudyStatus(str, Enum):
    BLOCKED = "BLOCKED"  # not supported as stated
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"  # a question is open
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"  # only the researcher's agreement is missing
    READY_FOR_PLANNING = "READY_FOR_PLANNING"  # 'plan' can be called. This is not an approval to run anything


class StudyNotReady(SchemaError):
    code = "STUDY_NOT_READY"


@dataclass(frozen=True)
class Question:
    about: str
    text: str
    #: Possible answers from the file or the registry. They are not ranked.
    choices: Tuple[str, ...] = ()
    #: 'program' or 'assistant'
    asked_by: str = "program"


@dataclass
class StudyRecord:
    #: The first words of the researcher. Never changed.
    question: str
    #: Everything the researcher wrote that led to a decision, with the time. The first entry is the question.
    messages: List[Dict[str, str]]
    created: str
    #: Path of the profile and identity of the inspected file. The data themselves are not stored.
    dataset: Optional[Dict[str, Any]] = None
    #: Field -> value, quote or reason, the confirming answer and its time.
    decisions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    #: Field -> value, source, quote, reason. Not confirmed.
    proposals: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    #: Decided fields that have to be confirmed again, and why.
    reviews: Dict[str, str] = field(default_factory=dict)
    #: Ambiguities that the assistant found in the words of the researcher.
    questions: List[Dict[str, str]] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)
    #: Result of ``assess_study`` after the last step: status, questions, observed facts, limitations.
    assessment: Dict[str, Any] = field(default_factory=dict)
    updated: Optional[str] = None
    tool: str = f"perturbseq-agent {__version__}"
    record_version: int = 1

    def values(self, with_proposals: bool = True) -> Dict[str, Any]:
        """Field -> value. A proposal counts before the decision that it would replace."""
        entries = {**self.decisions, **(self.proposals if with_proposals else {})}
        return {name: entry["value"] for name, entry in entries.items()}


@dataclass(frozen=True)
class StudyAssessment:
    """What follows from the record, as if all proposals were confirmed. Calculated again after each step."""

    status: StudyStatus
    to_confirm: Tuple[str, ...]
    questions: Tuple[Question, ...]
    restrictions: Tuple[str, ...]
    limitations: Tuple[str, ...]
    other_possible_analyses: Tuple[str, ...]
    #: Observed facts about the columns that the study uses, and nothing else of the file.
    observed: Dict[str, Any]
    cells: Dict[str, int]
    #: The same numbers without the proposals, if a proposal would replace a decision.
    cells_before: Optional[Dict[str, int]] = None


# --- Steps ------------------------------------------------------------------------------


def start_study(
    question: str, turn: Optional[Mapping[str, Any]] = None, profile: Any = None, profile_path: Optional[str] = None
) -> StudyRecord:
    """A new record. ``question`` is stored as it is."""
    if not isinstance(question, str) or not question.strip():
        raise SchemaError("'question' must contain the words of the researcher")
    now = _now()
    record = StudyRecord(question=question, messages=[{"time": now, "text": question}], created=now)
    return propose(record, turn or {}, profile, profile_path)


def propose(
    record: StudyRecord, turn: Mapping[str, Any], profile: Any = None, profile_path: Optional[str] = None
) -> StudyRecord:
    """Add an interpretation. It is checked completely before anything is stored, and it confirms nothing.

    ``turn`` has 'fields', 'questions' and 'message', all optional. ``profile_path`` connects an inspected file.
    """
    record = copy.deepcopy(record)
    turn = _turn(turn, {"message": str, "fields": dict, "questions": list})
    if profile_path is not None:
        _connect(record, read_profile(profile), profile_path)
    if "message" in turn:
        record.messages.append({"time": _now(), "text": turn["message"]})
    proposed, asked = turn.get("fields", {}), turn.get("questions", [])

    issues = validate_intent(proposed, [message["text"] for message in record.messages], profile)
    decided = {name: e["value"] for name, e in record.decisions.items() if name not in record.reviews}
    for name, entry in proposed.items():
        if isinstance(entry, dict) and name in decided and decided[name] == entry.get("value"):
            issues.append(Issue("ALREADY_DECIDED", name, f"the researcher has already confirmed {decided[name]!r}"))
    for item in asked:
        if not isinstance(item, dict) or set(item) != {"about", "text"} or not str(item["text"]).strip():
            issues.append(Issue("INVALID_VALUE", "questions", "each question needs exactly 'about' and 'text'"))
        elif item["about"] not in FIELDS:
            issues.append(Issue("UNKNOWN_FIELD", str(item["about"]), f"a question is about one of {list(FIELDS)}"))
        elif item["about"] in decided and item["about"] not in proposed:
            issues.append(Issue("ALREADY_DECIDED", item["about"], "do not ask again what was confirmed"))
    if issues:
        raise IntentError(issues)

    for name, entry in proposed.items():
        record.proposals[name] = {key: value for key, value in entry.items() if value is not None}
        _log(record, "proposed", name, new=entry["value"])
    record.questions += [dict(item) for item in asked if item not in record.questions]
    record.updated = _now()
    return refreshed(record, profile)


def confirm_decisions(
    record: StudyRecord, turn: Mapping[str, Any], profile: Any = None, via: str = WRITTEN
) -> StudyRecord:
    """Apply an answer of the researcher.

    ``turn`` has 'message' (the exact answer) and at least one of: 'accept', names of fields whose shown value is
    right; 'set', field -> value and quote, for a value that the answer states itself; 'withdraw', names of fields
    that no longer apply. ``via`` is stored with each decision. It is not a part of ``turn``, so an assistant that
    writes a turn cannot choose it.
    """
    record = copy.deepcopy(record)
    turn = _turn(turn, {"message": str, "accept": list, "set": dict, "withdraw": list})
    message = turn.get("message", "")
    accepted, stated, withdrawn = turn.get("accept", []), turn.get("set", {}), turn.get("withdraw", [])
    names = [*accepted, *stated, *withdrawn]
    issues = []
    if not message or message.strip() == record.question.strip():
        issues.append(Issue("NO_ANSWER", "message", "quote the answer that the researcher gave to the proposal"))
    if not names or len(set(map(str, names))) != len(names):
        issues.append(Issue("INVALID_VALUE", "turn", "name each field once, in 'accept', 'set' or 'withdraw'"))
    for name in accepted:
        if name not in record.proposals and name not in record.reviews:
            issues.append(Issue("NOTHING_TO_ACCEPT", str(name), "nothing was proposed that could be accepted"))
    for name in withdrawn:
        if name not in record.proposals and name not in record.decisions:
            issues.append(Issue("NOTHING_TO_ACCEPT", str(name), "there is nothing to withdraw"))
    for name, entry in stated.items():
        if not isinstance(entry, dict) or set(entry) != {"value", "quote"}:
            issues.append(Issue("INVALID_VALUE", name, "'set' needs exactly 'value' and 'quote'"))
        else:
            issues += validate_intent({name: {**entry, "source": STATED}}, [message], profile)
    if issues:
        raise IntentError(issues)

    now = _now()
    record.messages.append({"time": now, "text": message})
    for name in withdrawn:
        # A proposal is withdrawn first. The decision below it stays.
        gone = record.proposals.pop(name, None) or record.decisions.pop(name)
        if name not in record.decisions:
            record.reviews.pop(name, None)
        _log(record, "withdrawn", name, old=gone["value"])
    changed = []
    for name in [*accepted, *stated]:
        before = record.decisions.get(name)
        entry = {**stated[name], "source": STATED} if name in stated else record.proposals.get(name, before)
        record.proposals.pop(name, None)
        record.reviews.pop(name, None)
        record.decisions[name] = {**entry, "answer": message, "confirmed_at": now, "via": via}
        _log(record, "confirmed", name, old=before and before["value"], new=entry["value"])
        if before and before["value"] != entry["value"]:
            changed.append(name)
    for name in changed:
        for text in TEXT_DEPENDS_ON.get(name, ()):
            if text in record.decisions and text not in names and text not in record.proposals:
                record.reviews[text] = f"{name!r} was changed. Is this text still right?"
    record.questions = [q for q in record.questions if q["about"] not in (*accepted, *stated)]
    record.updated = _now()
    return refreshed(record, profile)


def planning_request(record: StudyRecord, profile: Any) -> Dict[str, Any]:
    """The request for ``plan`` and ``preview``, from confirmed decisions only."""
    assessment, result = _evaluate(record, profile)
    if assessment.status is not StudyStatus.READY_FOR_PLANNING or result is None:
        raise StudyNotReady(f"the state of the study is {assessment.status.value}; see 'study show'")
    return result.as_request()


# --- Assessment -------------------------------------------------------------------------


def assess_study(record: StudyRecord, profile: Any = None) -> StudyAssessment:
    """Status, open questions and limitations. Uses the existing confirmation, validation and planning."""
    return _evaluate(record, profile)[0]


def _evaluate(record: StudyRecord, profile: Any) -> Tuple[StudyAssessment, Optional[ConfirmedDataset]]:
    values = record.values()
    questions = [Question(q["about"], q["text"], asked_by="assistant") for q in record.questions]
    questions += _contradictions(values, profile)
    result = None
    if profile is not None:
        result, problem = _count(values, profile)
        questions += [Question("dataset", problem)] if problem else []
    study, _ = read_study(study_of(values))
    workflow = run(study, result.dataset if result else DatasetMetadata(name="not inspected", columns={}))

    restrictions = list(workflow.restrictions)
    if study.requested_analysis is not None and study.requested_analysis not in CAPABILITIES:
        restrictions.append(
            "Only registered analyses can be planned. This does not say whether another program could do it, and no "
            "other analysis is used instead."
        )
    restrictions += _stated_replication(values)
    if study.requested_analysis is None:
        purposes = tuple(f"{name}: {capability.purpose}" for name, capability in CAPABILITIES.items())
        questions.append(Question("requested_analysis", "Which of these would answer your question?", purposes))
    checks = [check for validation in workflow.validations for check in validation.checks]
    for check in checks if not restrictions else ():  # details do not matter for a request that is not supported
        if check.outcome is Outcome.MISSING and (result or _wording(check)):
            about = "dataset" if check.name.startswith("dataset_") else check.name
            questions.append(Question(about, check.message, _choices(check.name, profile)))
    if profile is None and not restrictions:
        questions.append(Question("dataset", "Which file (.h5ad) holds the data? It will be inspected read-only."))

    to_confirm = tuple(dict.fromkeys([*record.proposals, *record.reviews]))
    if restrictions:
        status = StudyStatus.BLOCKED
    elif questions:
        status = StudyStatus.NEEDS_CLARIFICATION
    else:
        status = StudyStatus.NEEDS_CONFIRMATION if to_confirm else StudyStatus.READY_FOR_PLANNING
    warnings = [c.message for c in checks if c.outcome is Outcome.WARNING and c.name != "availability"]
    replaced = any(name in record.decisions for name in record.proposals)
    earlier = _count(record.values(with_proposals=False), profile)[0] if replaced and profile is not None else None
    assessment = StudyAssessment(
        status=status,
        to_confirm=to_confirm,
        questions=tuple(dict.fromkeys(questions)),
        restrictions=tuple(dict.fromkeys(restrictions)),
        limitations=workflow.plan.limitations if workflow.plan else tuple(dict.fromkeys(warnings)),
        other_possible_analyses=tuple(workflow.other_possible_analyses),
        observed=_observed(values, profile),
        cells=_cells(result),
        cells_before=_cells(earlier) if earlier else None,
    )
    return assessment, result


def _wording(check: Any) -> bool:
    """Questions that can be answered without a file."""
    return check.name in FIELDS and not needs_file(check.name)


def _count(values: Mapping[str, Any], profile: Any) -> Tuple[Optional[ConfirmedDataset], Optional[str]]:
    """Count the groups in the file, or say why this is not possible."""
    try:
        return confirm(*read_study(study_of(values)), read_profile(profile)), None
    except DatasetChangedError:
        raise
    except SchemaError as error:
        return None, str(error)


def _cells(result: Optional[ConfirmedDataset]) -> Dict[str, int]:
    if result is None or not result.dataset.with_role("perturbation"):
        return {}  # zero perturbed cells would look like an observation
    unit = result.dataset.columns.get(result.question.experimental_unit or "")
    both = unit.n_units_with_both_groups if unit else None
    return {**result.counts, **({"units with both groups": both} if both is not None else {})}


def _contradictions(values: Mapping[str, Any], profile: Any) -> List[Question]:
    """Statements that do not agree with each other or with the file. The researcher decides which one is right."""
    found = []
    across, unit, columns = values.get("replication_across"), values.get("experimental_unit"), columns_of(values)
    role = columns.get(unit)
    if across and role and across != role:
        found.append(
            Question(
                "experimental_unit",
                f"The question asks for replication across {across!r}, but the unit {unit!r} is described as {role!r}. "
                "A result would hold for the unit only. Should the question or the unit be changed?",
            )
        )
    if profile is None:
        return found
    if across in UNIT_ROLES and not unit and across not in columns.values() and not _candidates(across, profile):
        found.append(
            Question(
                "replication_across",
                f"The question asks for replication across {across!r}, but no column of the file looks like one. Which "
                "column is it, or should the question be changed?",
            )
        )
    for name, number in values.get("design", {}).items():
        for column in (c for c, r in columns.items() if r == name and c in profile["columns"]):
            n = profile["columns"][column]["n_unique"]
            if n != number:
                text = f"You stated {number} x {name!r}, but column {column!r} has {n} values. Which one is right?"
                found.append(Question("design", text))
    return found


def _stated_replication(values: Mapping[str, Any]) -> List[str]:
    """The rule for the number of units, applied to numbers that the researcher gave in words."""
    capability = CAPABILITIES.get(values.get("requested_analysis"))
    across, design = values.get("replication_across"), values.get("design", {})
    if not capability or not capability.min_units or across not in design:
        return []
    result = ValidationResult(capability.id)
    _check_replication(result, capability, across, ColumnSummary(role=across, n_unique=design[across]))
    return result.messages(Outcome.FAILED)


def _candidates(role: str, profile: Any) -> List[str]:
    """Columns that the inspector proposed for this role, with what was observed. Same divisions are shown once."""
    groups: Dict[str, List[str]] = {}
    for candidate in profile["candidates"]:
        if candidate["role"] == role:
            column = profile["columns"][candidate["column"]]
            if len(column["placeholders"]) < column["n_unique"]:  # otherwise it holds only 'not available'
                groups.setdefault(column["grouping"], []).append(candidate["column"])
    lines = []
    for names in groups.values():
        column = profile["columns"][names[0]]
        same = f"; same division as {', '.join(names[1:5])}" if names[1:] else ""
        text = f"{names[0]} ({column['n_unique']} values, {column['n_missing']:,} cells missing{same})"
        lines.append((column["n_missing"], text))
    return [text for _, text in sorted(lines)]


def _choices(check: str, profile: Any) -> Tuple[str, ...]:
    if profile is None:
        return ()
    if check.endswith("_column"):
        return tuple(_candidates(check[: -len("_column")], profile))
    if check == "control_population":
        seen: Dict[str, str] = {}
        for name, labels in profile.get("control_labels", {}).items():
            text = ", ".join(f"{label!r} ({n:,} cells)" for label, n in labels.items())
            seen.setdefault(profile["columns"][name]["grouping"], f"label in {name}: {text}")
        return tuple(seen.values())
    if check == "experimental_unit":
        return tuple(f"{role}: {text}" for role in UNIT_ROLES for text in _candidates(role, profile))
    if check == "raw_counts":
        fits = [m for m in profile["matrices"] if m["whole_numbers"] and m["minimum"] is not None and m["minimum"] >= 0]
        return tuple(f"{m['location']} (sample holds only whole numbers, which is not a proof)" for m in fits)
    return ()


def _observed(values: Mapping[str, Any], profile: Any) -> Dict[str, Any]:
    if profile is None:
        return {}
    population = values.get("population")
    used = [*columns_of(values), values.get("experimental_unit"), *(population if isinstance(population, dict) else ())]
    keep = ("n_unique", "n_missing", "fingerprint")
    columns = {
        name: {key: profile["columns"][name][key] for key in keep}
        for name in dict.fromkeys(used)
        if name in profile["columns"]
    }
    return {"n_cells": profile["n_cells"], "n_genes": profile.get("n_genes"), "columns": columns}


# --- Record -----------------------------------------------------------------------------


def read_record(data: Any) -> StudyRecord:
    """Build a record from parsed JSON, so that a study can be resumed."""
    lists, dicts = ("messages", "questions", "history"), ("dataset", "decisions", "proposals", "reviews", "assessment")
    types = {**dict.fromkeys(lists, list), **dict.fromkeys(dicts, dict), "record_version": int}
    stated = _read(StudyRecord, data, "study record", types)
    absent = {"question", "messages", "created", "record_version"} - set(stated)
    if absent:
        raise SchemaError(f"this is not a study record: {sorted(absent)} is missing")
    if stated["record_version"] != 1:
        raise SchemaError(f"record_version {stated['record_version']} is not known to this program")
    for group in ("decisions", "proposals"):
        for name, entry in stated.get(group, {}).items():
            _check_type(f"{group}.{name}", entry, dict)
            wrong = check_value(name, entry.get("value")) if is_field(name) else "is not a known field"
            if wrong:
                raise SchemaError(f"{group}.{name}: {wrong}")
            if group == "decisions" and not str(entry.get("answer") or "").strip():
                raise SchemaError(f"decisions.{name} has no answer of the researcher")
    return StudyRecord(**stated)


def _connect(record: StudyRecord, profile: Mapping[str, Any], path: str) -> None:
    """Use this inspected file. Decisions about a file are checked again if its columns are not the same."""
    known = record.assessment.get("observed", {}).get("columns", {})
    current = profile["columns"]
    differ = [n for n, old in known.items() if n not in current or current[n]["fingerprint"] != old["fingerprint"]]
    if differ:
        for name in record.decisions:
            if needs_file(name):
                record.reviews[name] = f"another version of the data was connected; {differ} differ. Still right?"
    record.dataset = {
        "source": profile["source"],
        "profile": path,
        "inspected_at": profile["provenance"].get("inspected_at"),
    }
    _log(record, "connected", "dataset", new=profile["source"])


def refreshed(record: StudyRecord, profile: Any = None) -> StudyRecord:
    """The same record with a new assessment, for example when a study is resumed."""
    record = copy.deepcopy(record)
    record.assessment = asdict(assess_study(record, profile))
    record.assessment["status"] = record.assessment["status"].value
    return record


def _turn(turn: Any, allowed: Mapping[str, type]) -> Dict[str, Any]:
    _check_type("turn", turn, dict)
    if set(turn) - set(allowed):
        raise SchemaError(f"a turn can have {list(allowed)}, got {sorted(turn)}")
    for name, value in turn.items():
        _check_type(f"turn.{name}", value, allowed[name])
    return {name: value for name, value in turn.items() if value}


def _log(record: StudyRecord, action: str, name: str, old: Any = None, new: Any = None) -> None:
    record.history.append({"time": _now(), "action": action, "field": name, "old": old, "new": new})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
