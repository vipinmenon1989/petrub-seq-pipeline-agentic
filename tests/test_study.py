"""An interpretation is checked, a suggestion is never a decision, and only confirmed studies can be planned."""

import builtins
import json
import re
from dataclasses import asdict
from pathlib import Path

import make_demo_dataset
import pytest
import replay_conversation

from perturbseq_agent import cli
from perturbseq_agent.inspector import inspect_dataset
from perturbseq_agent.intent import FIELDS, ISSUE_CODES, IntentError, interpretation_schema, validate_intent
from perturbseq_agent.orchestrator import run
from perturbseq_agent.pipeline_adapter import preview
from perturbseq_agent.schemas import DatasetChangedError, SchemaError, read_request
from perturbseq_agent.state import State
from perturbseq_agent.study import StudyNotReady, StudyStatus, confirm_decisions, planning_request, propose
from perturbseq_agent.study import read_record, refreshed, start_study
from perturbseq_agent.workspace import ERROR_CODES as WORKSPACE_CODES

ROOT = Path(__file__).parents[1]
CONVERSATIONS = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in (ROOT / "evals" / "conversations").glob("*.json")
}
WORDS = ["Which genes respond to GENE_A in each cell type? Use the donor_id column."]


def suggested(value, reason="a reason"):
    return {"value": value, "source": "suggested", "reason": reason}


def stated(value, quote):
    return {"value": value, "source": "stated", "quote": quote}


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    return make_demo_dataset.write(tmp_path_factory.mktemp("data") / "screen.h5ad")


@pytest.fixture(scope="module")
def profile(dataset):
    return json.loads(json.dumps(asdict(inspect_dataset(dataset))))


def play(name, profile=None, steps=None):
    """The record after the steps of a written conversation, through the Python functions."""
    record = None
    for step in CONVERSATIONS[name]["steps"][:steps]:
        turn = dict(step["turn"])
        if step["action"] == "start":
            record = start_study(turn.pop("question"), turn)
        elif step["action"] == "propose":
            record = propose(record, turn, profile, "profile.json")
        else:
            record = confirm_decisions(record, turn, profile)
    return record


def codes(fields, words=WORDS, profile=None):
    return [issue.code for issue in validate_intent(fields, words, profile)]


# The border: what an interpretation may contain


@pytest.mark.parametrize(
    "name, entry, code",
    [
        ("p_value", suggested(0.01), "UNKNOWN_FIELD"),
        ("columns.", suggested("donor"), "UNKNOWN_FIELD"),
        ("cell_type_specific", suggested("yes"), "INVALID_VALUE"),
        ("control_population", suggested("untreated"), "INVALID_VALUE"),
        ("design", suggested({"donor": "three"}), "INVALID_VALUE"),
        ("design", suggested({"patients": 3}), "INVALID_VALUE"),
        ("perturbation", suggested(None), "INVALID_VALUE"),
        ("perturbation", "GENE_A", "INVALID_VALUE"),
        ("perturbation", {**suggested("GENE_A"), "confirmed": True}, "INVALID_VALUE"),
        ("perturbation", {"value": "GENE_A", "source": "confirmed"}, "NOT_A_CONFIRMATION"),
        ("perturbation", {"value": "GENE_A", "source": "observed"}, "NOT_A_CONFIRMATION"),
        ("perturbation", stated("GENE_A", "loss of GENE_A"), "QUOTE_NOT_FOUND"),
        ("perturbation", stated("GENE_A", "GENE"), "QUOTE_NOT_FOUND"),  # a part of a word is not a quote
        ("perturbation", stated("GENE_B", "GENE_A"), "NOT_LITERAL"),
        ("perturbation", stated("GENE", "respond to GENE_A"), "NOT_LITERAL"),
        ("requested_analysis", stated("replicate_pseudobulk", "Which genes respond"), "NOT_LITERAL"),
        ("perturbation", suggested("GENE_A", " "), "REASON_MISSING"),
        ("experimental_unit", suggested("donor_id"), "NO_DATASET"),
    ],
)
def test_a_faulty_interpretation_is_refused(name, entry, code):
    assert codes({name: entry}) == [code]


@pytest.mark.parametrize(
    "name, value",
    [
        ("columns.patient", "donor"),
        ("experimental_unit", "patient"),
        ("control_labels", ["scrambled"]),
        ("raw_counts", "layers/raw"),
        ("population", {"timepoint": ["day_30"]}),
        ("population", {"induction": ["day_30"]}),
    ],
)
def test_metadata_that_is_not_in_the_file_is_refused(name, value, profile):
    assert codes({name: suggested(value)}, profile=profile) == ["NOT_IN_DATASET"]


@pytest.mark.parametrize(
    "name, text, found",
    [("HLA", "loss of HLA-A", False), ("KMT2C", "KMT2C-perturbed cells", True), ("std_pool", "use STD pool", True)],
)
def test_a_name_is_recognized_only_as_a_whole(name, text, found):
    assert (codes({"perturbation": stated(name, text)}, [text]) == []) is found


def test_valid_fields_are_accepted(profile):
    fields = {
        "perturbation": stated("GENE_A", "respond to gene_a"),
        "cell_type_specific": stated(True, "in each cell type"),
        "experimental_unit": stated("donor_id", "the donor_id column"),
        "columns.donor_id": stated("donor", "donor_id column"),
        "population": suggested({"induction": ["induced"]}),
        "raw_counts": suggested("layers/counts"),
    }
    assert codes(fields, profile=profile) == []


def test_nothing_is_stored_if_one_field_is_refused():
    record = start_study(WORDS[0])
    with pytest.raises(IntentError) as error:
        propose(record, {"fields": {"perturbation": suggested("GENE_A"), "donors": suggested(3)}})
    assert [issue.field for issue in error.value.issues] == ["donors"]
    assert record.proposals == {} and len(record.history) == 0


def test_the_schema_for_language_models_has_the_same_fields():
    schema = interpretation_schema()["properties"]["fields"]
    assert set(schema["properties"]) == set(FIELDS)
    assert schema["properties"]["perturbation"]["properties"]["source"]["enum"] == ["stated", "suggested"]
    json.dumps(schema)


# The demonstrations


def test_a_complete_question_still_needs_the_researcher(profile):
    first = play("complete_question", steps=1)
    assert first.assessment["status"] == "NEEDS_CLARIFICATION"
    proposed = play("complete_question", profile, steps=2)
    assert (proposed.assessment["status"], proposed.decisions) == ("NEEDS_CONFIRMATION", {})
    with pytest.raises(StudyNotReady):
        planning_request(proposed, profile)
    confirmed = play("complete_question", profile)
    assert confirmed.assessment["status"] == "READY_FOR_PLANNING"
    workflow = run(*read_request(json.loads(json.dumps(planning_request(confirmed, profile)))))
    assert workflow.current is State.AWAITING_APPROVAL and workflow.plan.experimental_unit == "donor_id"
    assert any("60 cells of the file are outside" in text for text in workflow.plan.limitations)
    status = preview(workflow, None)[0].status
    assert (status["configuration"], status["execution"]) == ("INCOMPLETE", "NOT_AUTHORIZED")


def test_a_vague_question_gets_questions_and_no_analysis():
    record = play("vague_question")
    assert record.assessment["status"] == "NEEDS_CLARIFICATION"
    assert "requested_analysis" not in record.values()
    asked = {question["about"]: question for question in record.assessment["questions"]}
    assert {"objective", "replication_across", "requested_analysis", "dataset"} == set(asked)
    assert len(asked["requested_analysis"]["choices"]) == 3


def test_one_donor_on_four_lanes_is_not_supported():
    record = play("one_donor")
    assert record.assessment["status"] == "BLOCKED"
    assert "1 independent unit(s)" in record.assessment["restrictions"][0]
    assert "not evidence of no effect" in record.assessment["restrictions"][0]


def test_an_unknown_analysis_is_not_replaced():
    record = play("unsupported_analysis")
    assert record.assessment["status"] == "BLOCKED" and record.assessment["questions"] == ()
    assert record.values()["requested_analysis"] == "RNA velocity"


def test_a_changed_decision_keeps_the_others(profile):
    before = play("changed_decision", profile, steps=3)
    proposed = play("changed_decision", profile, steps=4)
    assert proposed.decisions == {**proposed.decisions, "population": proposed.decisions["population"]}
    assert proposed.decisions["population"]["value"] == "all_cells"  # until the researcher agrees
    assert proposed.assessment["cells_before"]["perturbed"] == 200 and proposed.assessment["cells"]["perturbed"] == 180
    after = play("changed_decision", profile, steps=5)
    assert after.decisions["population"]["value"] == {"induction": ["induced"]}
    assert list(after.reviews) == ["comparison_population"]  # a text that can now be wrong
    with pytest.raises(StudyNotReady):
        planning_request(after, profile)
    for name in set(before.decisions) - {"population"}:
        assert after.decisions[name]["value"] == before.decisions[name]["value"]
    last = after.history[-1]
    assert (last["action"], last["old"], last["new"]) == ("confirmed", "all_cells", {"induction": ["induced"]})
    final = play("changed_decision", profile)
    assert final.assessment["status"] == "READY_FOR_PLANNING"
    assert final.question == before.question  # the first words are never changed


# Confirmation


@pytest.mark.parametrize(
    "turn, code",
    [
        ({"accept": ["perturbation"]}, "NO_ANSWER"),
        (
            {"message": CONVERSATIONS["vague_question"]["steps"][0]["turn"]["question"], "accept": ["perturbation"]},
            None,
        ),
        ({"message": "Yes", "accept": ["objective"]}, "NOTHING_TO_ACCEPT"),
        ({"message": "Yes", "withdraw": ["objective"]}, "NOTHING_TO_ACCEPT"),
        ({"message": "Yes", "accept": ["perturbation"], "withdraw": ["perturbation"]}, "INVALID_VALUE"),
        ({"message": "Yes"}, "INVALID_VALUE"),
        ({"message": "Yes", "set": {"replication_across": {"value": "donor", "quote": "donors"}}}, "QUOTE_NOT_FOUND"),
        ({"message": "The best", "set": {"requested_analysis": {"value": "x_test", "quote": "best"}}}, "NOT_LITERAL"),
    ],
)
def test_a_confirmation_needs_a_real_answer(turn, code):
    with pytest.raises(IntentError) as error:
        confirm_decisions(play("vague_question"), turn)
    assert error.value.issues[0].code == (code or "NO_ANSWER")


def test_an_answer_can_state_a_value_itself():
    turn = {"message": "Across donors.", "set": {"replication_across": {"value": "donor", "quote": "Across donors"}}}
    record = confirm_decisions(play("vague_question"), turn)
    assert record.decisions["replication_across"]["answer"] == "Across donors."
    assert "replication_across" not in [question["about"] for question in record.questions]


def test_what_was_decided_is_not_asked_again(profile):
    record = play("complete_question", profile)
    for turn in (
        {"questions": [{"about": "experimental_unit", "text": "Which unit?"}]},
        {"fields": {"experimental_unit": suggested("donor_id")}},
    ):
        with pytest.raises(IntentError) as error:
            propose(record, turn, profile)
        assert error.value.issues[0].code == "ALREADY_DECIDED"


def test_a_withdrawn_proposal_leaves_the_decision(profile):
    record = play("changed_decision", profile, steps=4)
    record = confirm_decisions(record, {"message": "No, keep all cells.", "withdraw": ["population"]}, profile)
    assert record.decisions["population"]["value"] == "all_cells" and record.proposals == {}
    assert record.assessment["status"] == "READY_FOR_PLANNING"


# Agreement between question, decisions and file


def assess(profile, **changes):
    record = play("complete_question", profile, steps=2)
    return propose(record, {"fields": {name.replace("__", "."): e for name, e in changes.items()}}, profile).assessment


def test_contradictions_become_questions(profile):
    found = assess(profile, experimental_unit=suggested("lane_id"), columns__lane_id=suggested("lane"))
    assert any("across 'donor'" in q["text"] and "'lane'" in q["text"] for q in found["questions"])
    found = assess(profile, design=suggested({"donor": 5}))
    assert any("5 x 'donor'" in q["text"] and "3 values" in q["text"] for q in found["questions"])
    found = assess(profile, control_labels=suggested(["GENE_A"]))
    assert any("at the same time" in q["text"] for q in found["questions"])


def test_missing_donors_are_noticed(tmp_path):
    path = make_demo_dataset.write(tmp_path / "screen.h5ad", "no_unit")
    found = json.loads(json.dumps(asdict(inspect_dataset(path))))
    record = propose(play("complete_question", steps=1), {}, found, "profile.json")
    assert any(q["about"] == "replication_across" and "no column" in q["text"] for q in record.assessment["questions"])
    assert record.assessment["cells"] == {}  # no perturbation column yet, so no number


def test_open_questions_show_the_choices(profile):
    record = propose(play("complete_question", steps=1), {}, profile, "profile.json")
    choices = {question["about"]: question["choices"] for question in record.assessment["questions"]}
    assert len(choices["cell_type_column"]) == 2 and choices["experimental_unit"][0].startswith("donor: donor_id")
    assert choices["control_population"] == ("label in target_gene: 'non-targeting' (200 cells)",)


# State


def test_a_study_can_be_resumed(profile):
    record = play("complete_question", profile)
    again = read_record(json.loads(json.dumps(asdict(record))))
    assert refreshed(again, profile).assessment["status"] == "READY_FOR_PLANNING"
    assert planning_request(again, profile)["question"]["perturbation"] == "GENE_A"


def test_a_record_holds_no_cells_and_no_donor_names(profile):
    text = json.dumps(asdict(play("complete_question", profile)))
    assert "cell_1" not in text and '"D1"' not in text


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda r: r["decisions"]["population"].update(value="some"), "population"),
        (lambda r: r["decisions"]["population"].pop("answer"), "no answer"),
        (lambda r: r["decisions"].update(power={"value": 1, "answer": "x"}), "not a known field"),
        (lambda r: r.update(record_version=2), "not known"),
        (lambda r: r.pop("question"), "missing"),
        (lambda r: r.update(approved=True), "unknown fields"),
    ],
)
def test_a_damaged_record_is_refused(change, message, profile):
    data = json.loads(json.dumps(asdict(play("complete_question", profile))))
    change(data)
    with pytest.raises(SchemaError, match=message):
        read_record(data)


def test_other_data_need_new_confirmations(profile, tmp_path):
    record = play("complete_question", profile)
    same = propose(record, {}, profile, "again.json")
    assert same.reviews == {}
    path = make_demo_dataset.write(tmp_path / "other.h5ad", "unclear_label")
    other = json.loads(json.dumps(asdict(inspect_dataset(path))))
    moved = propose(record, {}, other, "other.json")
    assert {"experimental_unit", "control_labels", "columns.target_gene"} <= set(moved.reviews)
    assert "objective" not in moved.reviews and moved.assessment["status"] != "READY_FOR_PLANNING"


def test_a_changed_file_is_noticed(profile, tmp_path):
    record = play("complete_question", profile)
    path = make_demo_dataset.write(tmp_path / "screen.h5ad", "unclear_label")
    with pytest.raises(DatasetChangedError):
        refreshed(record, {**profile, "source": str(path)})


def test_no_state_allows_an_execution():
    assert {status.value for status in StudyStatus} == {
        "BLOCKED",
        "NEEDS_CLARIFICATION",
        "NEEDS_CONFIRMATION",
        "READY_FOR_PLANNING",
    }


# Command line


def test_the_conversation_works_on_the_command_line(tmp_path):
    text = replay_conversation.replay(ROOT / "evals/conversations/complete_question.json", tmp_path / "study")
    assert "No language model was used" in text
    assert "State: AWAITING_APPROVAL" in text and "NOT_AUTHORIZED" in text
    assert {p.name for p in (tmp_path / "study").iterdir()} == {
        "conversation.study.json",
        "profile.json",
        "request.json",
        "screen.h5ad",
    }


def test_errors_of_the_command_line_change_nothing(tmp_path, capsys):
    record, turn = tmp_path / "a.study.json", tmp_path / "turn.json"
    turn.write_text(json.dumps({"question": WORDS[0]}))
    assert cli.main(["study", "start", str(tmp_path / "a.json"), str(turn)]) == 2  # Git would not ignore this name
    assert cli.main(["study", "start", str(record), str(turn)]) == 0
    before = record.read_text()
    assert cli.main(["study", "start", str(record), str(turn)]) == 2
    turn.write_text(json.dumps({"fields": {"perturbation": stated("GENE_A", "never written")}}))
    capsys.readouterr()
    assert cli.main(["study", "propose", str(record), str(turn)]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert (error["code"], error["issues"][0]["code"]) == ("INTENT_REJECTED", "QUOTE_NOT_FOUND")
    assert cli.main(["study", "request", str(record), "--export", str(tmp_path / "r.json")]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "STUDY_NOT_READY"
    assert record.read_text() == before and {p.name for p in tmp_path.iterdir()} == {"a.study.json", "turn.json"}


def test_a_question_without_a_file_needs_no_h5py(monkeypatch):
    real = builtins.__import__
    monkeypatch.setattr(
        builtins,
        "__import__",
        lambda n, *a, **k: (_ for _ in ()).throw(ImportError(n)) if n == "h5py" else real(n, *a, **k),
    )
    assert play("one_donor").assessment["status"] == "BLOCKED"


def test_study_records_are_ignored_by_git():
    assert "*.study.json" in (ROOT / ".gitignore").read_text().splitlines()


def test_the_mcp_contract_names_existing_functions_and_codes():
    page = (ROOT / "docs/architecture/mcp-study-tools.md").read_text(encoding="utf-8")
    for module, name in re.findall(r"`perturbseq_agent\.(\w+)\.(\w+)`", page):
        assert hasattr(__import__(f"perturbseq_agent.{module}", fromlist=[name]), name), name
    errors = page.split("\n## Errors\n")[1]
    assert set(re.findall(r"^\| `([A-Z_]+)` \|", errors, re.MULTILINE)) == {
        *ISSUE_CODES,
        *WORKSPACE_CODES,
        *("INTENT_REJECTED", "INVALID_INPUT", "DATASET_CHANGED"),
    }
