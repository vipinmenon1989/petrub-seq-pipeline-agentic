"""Readable output of ``study``: what was said, what is proposed, what is decided, and what is open."""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

from .inspection_text import _printable, sections
from .study import StudyRecord

NEXT = {
    "BLOCKED": "Not supported as stated. Discuss the reason; do not change the question only to obtain a plan.",
    "NEEDS_CLARIFICATION": "Answer the open questions. Nothing is planned before.",
    "NEEDS_CONFIRMATION": "Check each value under TO CONFIRM and say what is right or wrong.",
    "READY_FOR_PLANNING": "Everything is confirmed. 'study request' writes the input of 'plan'. Nothing will be run.",
}


def study_text(record: StudyRecord) -> str:
    found = record.assessment
    lines = [f"STUDY: {found['status']}", "", f'Question, as asked: "{" ".join(record.question.split())}"']
    lines.append(f"Dataset: {record.dataset['source'] if record.dataset else 'none inspected'}")
    answers = list(dict.fromkeys(entry["answer"] for entry in record.decisions.values()))
    lines += sections(
        ("CONFIRMED BY THE RESEARCHER", list(_decisions(record, answers))),
        ("ANSWERS", [f'[{number}] "{" ".join(answer.split())}"' for number, answer in enumerate(answers, 1)]),
        ("TO CONFIRM, not decided yet", list(_proposals(record))),
    )
    if found["observed"]:
        lines += ["", f"OBSERVED IN THE FILE: {found['observed']['n_cells']:,} cells"]
        for name, column in found["observed"]["columns"].items():
            lines.append(f"  - {name}: {column['n_unique']} values, {column['n_missing']:,} cells missing")
        lines += _cells(found)
    questions = [_question(question) for question in found["questions"]]
    lines += sections(
        ("WHY THIS CANNOT BE SUPPORTED, if the interpretation above is right", found["restrictions"]),
        ("OPEN QUESTIONS", questions),
        ("LIMITATIONS", found["limitations"]),
        ("Not requested, but potentially available", found["other_possible_analyses"]),
    )
    return _printable("\n".join([*lines, "", f"NEXT: {NEXT[found['status']]}"]).split("\n"))


def confirmation_form(record: StudyRecord) -> str:
    """What the researcher is asked to confirm. Used where the program asks the person itself."""
    found = record.assessment
    lines = [f'Question, as recorded: "{" ".join(record.question.split())}"']
    lines += sections(
        ("PLEASE CHECK EACH VALUE", list(_proposals(record))),
        ("CELLS, if these values are right", [line.strip(" -") for line in _cells(found)]),
        ("STILL OPEN", [_question(question) for question in found["questions"]]),
        ("LIMITATIONS", found["limitations"]),
    )
    return _printable("\n".join(lines).split("\n"))


def _value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _basis(entry: Dict[str, Any]) -> str:
    said = f'you wrote "{entry["quote"]}"' if entry.get("quote") else ""
    return said if entry["source"] == "stated" else "; ".join(filter(None, [f"suggested: {entry['reason']}", said]))


def _decisions(record: StudyRecord, answers: List[str]) -> Iterator[str]:
    for name, entry in record.decisions.items():
        if name not in record.reviews:
            yield f"{name} = {_value(entry['value'])}   [{answers.index(entry['answer']) + 1}]"


def _proposals(record: StudyRecord) -> Iterator[str]:
    for name, entry in record.proposals.items():
        old = record.decisions.get(name)
        replaces = f"   REPLACES your decision {_value(old['value'])}" if old else ""
        note = "   Only you know whether these are independent samples." if name == "experimental_unit" else ""
        yield f"{name} = {_value(entry['value'])}   ({_basis(entry)}){replaces}{note}"
    for name, reason in record.reviews.items():
        if name not in record.proposals:
            yield f"{name} = {_value(record.decisions[name]['value'])}   (confirmed earlier; {reason})"


def _cells(found: Dict[str, Any]) -> List[str]:
    before = found.get("cells_before") or {}
    lines = []
    for name, number in found["cells"].items():
        was = f"   (with your present decision: {before[name]:,})" if before.get(name, number) != number else ""
        lines.append(f"  - {name if name.startswith('units') else 'cells ' + name}: {number:,}{was}")
    return lines


def _question(question: Dict[str, Any]) -> str:
    return "\n".join([question["text"], *(f"      * {choice}" for choice in question["choices"])])
