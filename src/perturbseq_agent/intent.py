"""The border between an interpretation, for example by a language model, and the planning code.

A language model reads the researcher's words and returns fields in a fixed JSON form. This module decides whether
such fields may enter a study. It contains no language model and does not interpret text: it compares values with the
allowed fields, quotes with the words of the researcher, and names with the inspected file.

    {"perturbation": {"value": "GENE_A", "source": "stated", "quote": "GENE_A perturbation"},
     "requested_analysis": {"value": "replicate_pseudobulk", "source": "suggested", "reason": "..."}}

A value is 'stated' (the researcher's words say it) or 'suggested' (somebody concluded it). Nothing is 'confirmed'
here. Confirmation is a later answer of the researcher, see ``study.py``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from .capabilities import CAPABILITIES
from .confirmation import ALL_CELLS, read_study
from .inspector import TECHNICAL_ROLES, UNIT_ROLES
from .schemas import COLUMN_ROLES, BiologicalQuestion, SchemaError

STATED, SUGGESTED = "stated", "suggested"
CONTROLS = ("non_targeting", "other_cells")
#: 'columns.<name of the column>': the role of one column.
COLUMN = "columns."
SAMPLES = (*UNIT_ROLES, *TECHNICAL_ROLES)

#: Field -> what it means. The text is also given to the language model, see ``interpretation_schema``.
FIELDS: Dict[str, str] = {
    "objective": "What the researcher wants to find out, in one sentence and without additions.",
    "perturbation": "The perturbed gene or target, written as in the dataset.",
    "comparison_population": "The cells in which the effect is studied, in words.",
    "control_population": "Kind of control: 'non_targeting' or 'other_cells'.",
    "cell_type_specific": "true if the answer is wanted for each cell type separately.",
    "replication_across": "Across which kind of independent sample the effect should recur, as the question says it.",
    "design": "Numbers of samples that the researcher stated in words, for example {'donor': 1, 'lane': 4}.",
    "requested_analysis": "One analysis. Known here: "
    + "; ".join(f"{name}: {capability.purpose}" for name, capability in CAPABILITIES.items()),
    "experimental_unit": "Column of the file that identifies the independent samples.",
    "control_labels": "Labels of the non-targeting control cells in the perturbation column.",
    "raw_counts": "Matrix with the raw counts: 'X' or 'layers/<name>'; false if the file has none.",
    "population": f"The cells to analyse: '{ALL_CELLS}', or a column with the values to keep.",
}
#: Fields that name something in a file, so they need an inspected file.
DATA_FIELDS = ("experimental_unit", "control_labels", "raw_counts", "population")
#: Names and labels. 'stated' is accepted only if the researcher wrote exactly this name.
LITERAL_FIELDS = ("perturbation", "requested_analysis", *DATA_FIELDS)
QUESTION_FIELDS = tuple(f.name for f in fields(BiologicalQuestion))


@dataclass(frozen=True)
class Issue:
    """Why a field was not accepted."""

    code: str
    field: str
    message: str


#: Every code that an issue can have.
ISSUE_CODES = {
    "UNKNOWN_FIELD": "The field does not exist",
    "INVALID_VALUE": "The value has the wrong type or is not one of the allowed values",
    "NOT_A_CONFIRMATION": "The source is neither 'stated' nor 'suggested'; a proposal cannot confirm itself",
    "QUOTE_NOT_FOUND": "The quoted words do not occur in what the researcher wrote",
    "NOT_LITERAL": "A name is called 'stated', but the quoted words do not contain it",
    "REASON_MISSING": "A suggestion has no reason",
    "NO_DATASET": "The field names something in a file, but no file was inspected",
    "NOT_IN_DATASET": "The column, label or matrix does not exist in the inspected file",
    "ALREADY_DECIDED": "The researcher has already decided this",
    "NOTHING_TO_ACCEPT": "There is no proposal for this field",
    "NO_ANSWER": "A confirmation needs an answer of the researcher that came after the proposal",
}


class IntentError(SchemaError):
    """An interpretation or a confirmation was refused. Nothing of it was stored."""

    code = "INTENT_REJECTED"

    def __init__(self, issues: Iterable[Issue]):
        self.issues = list(issues)
        super().__init__("; ".join(f"{i.field}: {i.message} ({i.code})" for i in self.issues))


def is_field(name: str) -> bool:
    return name in FIELDS or (name.startswith(COLUMN) and len(name) > len(COLUMN))


def needs_file(name: str) -> bool:
    return name in DATA_FIELDS or name.startswith(COLUMN)


def columns_of(values: Mapping[str, Any]) -> Dict[str, str]:
    """Column -> role, from the fields 'columns.<name>'."""
    return {name[len(COLUMN) :]: role for name, role in values.items() if name.startswith(COLUMN)}


def study_of(values: Mapping[str, Any]) -> Dict[str, Any]:
    """The same values as a study file, which ``confirm`` reads."""
    confirmed = {name: values[name] for name in ("control_labels", "raw_counts", "population") if name in values}
    return {
        "question": {name: values[name] for name in QUESTION_FIELDS if name in values},
        "confirmed": {"columns": columns_of(values), **confirmed},
    }


def check_value(name: str, value: Any) -> Optional[str]:
    """What is wrong with the value, or None. Uses the rules of the study file where they exist."""
    if value is None or value in ("", [], {}):
        return "is empty. Leave out what is not known"
    if name == "control_population" and value not in CONTROLS:
        return f"must be one of {CONTROLS}, got {value!r}"
    if name == "replication_across":
        return None if value in SAMPLES else f"must be one of {SAMPLES}, got {value!r}"
    if name == "design":
        if not isinstance(value, dict) or set(value) - set(SAMPLES):
            return f"must give numbers for some of {SAMPLES}, got {value!r}"
        wrong = [n for n in value.values() if not isinstance(n, int) or isinstance(n, bool) or n < 0]
        return f"must contain whole numbers, got {wrong}" if wrong else None
    try:
        read_study(study_of({name: value}))
    except SchemaError as error:
        return str(error)
    return None


def validate_intent(
    proposed: Mapping[str, Any], words: Sequence[str], profile: Optional[Mapping[str, Any]] = None
) -> List[Issue]:
    """Every reason not to accept the proposed fields. An empty list means that they can be shown to the researcher.

    ``words`` is what the researcher wrote, and ``profile`` the output of ``inspect``.
    """
    issues = []
    for name, entry in proposed.items():
        problem = _first_problem(name, entry, words, profile)
        if problem:
            issues.append(Issue(problem[0], name, problem[1]))
    return issues


def _first_problem(name: str, entry: Any, words: Sequence[str], profile: Optional[Mapping[str, Any]]) -> Any:
    if not is_field(name):
        return "UNKNOWN_FIELD", f"allowed are {[*FIELDS, COLUMN + '<name>']}"
    if not isinstance(entry, dict) or "value" not in entry or set(entry) - {"value", "source", "quote", "reason"}:
        return "INVALID_VALUE", "must have 'value' and 'source', with 'quote' or 'reason', and nothing else"
    value, source, quote, reason = (entry.get(key) for key in ("value", "source", "quote", "reason"))
    wrong = check_value(name, value)
    if wrong:
        return "INVALID_VALUE", wrong
    if source not in (STATED, SUGGESTED):
        return "NOT_A_CONFIRMATION", f"the source must be {STATED!r} or {SUGGESTED!r}, got {source!r}"
    if source == SUGGESTED and not (isinstance(reason, str) and reason.strip()):
        return "REASON_MISSING", "say why this is suggested"
    if quote is not None or source == STATED:
        if not isinstance(quote, str) or not any(_occurs(quote, text) for text in words):
            return "QUOTE_NOT_FOUND", f"the researcher did not write {quote!r}"
    if source == STATED and (name in LITERAL_FIELDS or name.startswith(COLUMN)):
        absent = [text for text in _names(name, value) if not _occurs(text, quote)]
        if absent:
            return "NOT_LITERAL", f"the quote does not contain {absent}. Make it a suggestion, with a reason"
    if needs_file(name):
        if profile is None:
            return "NO_DATASET", "inspect the file first"
        missing = _not_in_file(name, value, profile)
        if missing:
            return "NOT_IN_DATASET", missing
    return None


def _occurs(part: str, text: str) -> bool:
    """Whole names only: 'GENE' does not occur in 'GENE_A' or 'GENE-B2'. 'std_pool' may be written 'std pool'."""
    words = [re.escape(word) for word in re.split(r"[\s_]+", part.replace("\u2019", "'")) if word]
    if not any(c.isalnum() for c in part):
        return False
    pattern = r"(?<!\w)(?<!\w-)(?i:" + r"[\s_]+".join(words) + r")(?!\w|-[A-Z0-9])"
    return bool(re.search(pattern, text.replace("\u2019", "'")))


def _names(name: str, value: Any) -> List[str]:
    """The names inside a value, which the researcher must have written."""
    if name.startswith(COLUMN):
        return [name[len(COLUMN) :]]
    if isinstance(value, dict):
        return [*value, *(str(v) for values in value.values() for v in values)]
    if isinstance(value, list):
        return [str(v) for v in value]
    return [value] if isinstance(value, str) else []


def _not_in_file(name: str, value: Any, profile: Mapping[str, Any]) -> Optional[str]:
    columns = profile["columns"]
    if name == "raw_counts":
        known = [matrix["location"] for matrix in profile["matrices"]]
        return None if value is False or value in known else f"{value!r} is not a matrix of the file: {known}"
    if name == "control_labels":
        listed = {label for column in columns.values() for label in column["values"] or ()}
        complete = all(column["values"] is not None or column["kind"] == "number" for column in columns.values())
        absent = [label for label in value if str(label) not in listed]
        # A column with many labels is not listed. Then 'confirm' looks for the label in the file itself.
        return f"no column has the label {absent}" if absent and complete else None
    if name == "population":
        wanted = value if isinstance(value, dict) else {}
    else:
        wanted = {name[len(COLUMN) :] if name.startswith(COLUMN) else value: []}
    for column, labels in wanted.items():
        if column not in columns:
            return f"{column!r} is not a column of the file"
        known = columns[column]["values"]
        absent = [label for label in labels if known is not None and str(label) not in known]
        if absent:
            return f"column {column!r} has no value {absent}; it has {list(known)}"
    return None


def interpretation_schema() -> Dict[str, Any]:
    """JSON Schema of an interpretation, for any model that can return structured output."""
    text = {"type": "string"}

    def entry(description: str, value: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "type": "object",
            "description": description,
            "properties": {
                "value": value,
                "source": {"enum": [STATED, SUGGESTED]},
                "quote": {**text, "description": "The exact words of the researcher. Required for 'stated'"},
                "reason": {**text, "description": "Why this is suggested. Required for 'suggested'"},
            },
            "required": ["value", "source"],
            "additionalProperties": False,
        }

    values: Dict[str, Dict[str, Any]] = {name: text for name in FIELDS}
    values["control_population"] = {"enum": list(CONTROLS)}
    values["cell_type_specific"] = {"type": "boolean"}
    values["replication_across"] = {"enum": list(SAMPLES)}
    values["design"] = {"type": "object", "additionalProperties": {"type": "integer", "minimum": 0}}
    values["control_labels"] = {"type": "array", "items": text}
    values["raw_counts"] = {"anyOf": [text, {"const": False}]}
    labels = {"type": "object", "additionalProperties": {"type": "array", "items": text}}
    values["population"] = {"anyOf": [{"const": ALL_CELLS}, labels]}
    question = {"about": {"enum": list(FIELDS)}, "text": text}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Interpretation of a Perturb-seq question",
        "type": "object",
        "properties": {
            "message": {**text, "description": "New words of the researcher, copied exactly"},
            "fields": {
                "type": "object",
                "description": "Only what was stated or can be suggested with a reason. Leave out everything else",
                "properties": {name: entry(FIELDS[name], value) for name, value in values.items()},
                "patternProperties": {
                    rf"^{re.escape(COLUMN)}.+": entry("Role of this column of the file", {"enum": list(COLUMN_ROLES)})
                },
                "additionalProperties": False,
            },
            "questions": {
                "type": "array",
                "description": "What is ambiguous in the words of the researcher",
                "items": {
                    "type": "object",
                    "properties": question,
                    "required": list(question),
                    "additionalProperties": False,
                },
            },
        },
        "additionalProperties": False,
    }
