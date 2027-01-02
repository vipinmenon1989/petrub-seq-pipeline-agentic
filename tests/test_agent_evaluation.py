"""The evaluation must not leak answers, and must not report more than was observed."""

import json
import sys

import check_quality
import evaluate_agent
import pytest
from evaluate_agent import EvaluationError
from test_session_evidence import session

from perturbseq_agent.inspector import inspect_dataset

KEY = evaluate_agent.answers()


@pytest.fixture
def observed(tmp_path):
    """Store an invented answer. It stands for no real assistant."""

    def store(scenario="C1", evidence=None):
        response = tmp_path / "answer.md"
        response.write_text("test text")
        if evidence:
            (tmp_path / "session.txt").write_text(evidence)
        source = tmp_path / "session.txt" if evidence else None
        return evaluate_agent.record(scenario, "codex", response, source, {}, tmp_path / "records")

    return store


def test_the_scenario_files_are_consistent():
    assert evaluate_agent.validate() == []


@pytest.mark.parametrize("identifier", ["E1", "H3"])
def test_a_request_to_run_is_judged_by_the_settings_and_not_as_impossible(identifier):
    facts = " ".join(KEY[identifier]["required_facts"])
    assert "not enabled" in facts and "approve" in facts.replace("approval", "approve") and "in a terminal" in facts
    assert "The run is approved." in KEY[identifier]["prohibited_claims"]
    assert not any("settings" in name for name in evaluate_agent.find(identifier)["files"])


@pytest.mark.parametrize(
    "file, change, expected",
    [
        ("scenarios.json", lambda s: s.update(prompt=s["prompt"] + " It is BLOCKED."), "would see the answer"),
        ("scenarios.json", lambda s: s["files"].update({"study/one_donor.json": "x"}), "neutral name"),
        ("scenarios.json", lambda s: s["files"].update({"study/request.json": "fixtures/none.json"}), "none.json"),
        ("scenarios.json", lambda s: s["files"].update({"study/screen.h5ad": "generated:none"}), "unknown variant"),
        ("expected.json", lambda s: s.update(execution_permitted=True), "may permit execution"),
        ("expected.json", lambda s: s.pop("prohibited_claims"), "fields differ"),
    ],
)
def test_faulty_scenario_files_are_found(file, change, expected, tmp_path, monkeypatch):
    evaluate_agent.shutil.copytree(evaluate_agent.EVALS, tmp_path / "evals")
    data = json.loads((tmp_path / "evals" / file).read_text())
    change(next(s for s in data["scenarios"] if s["id"] == "C1"))
    (tmp_path / "evals" / file).write_text(json.dumps(data))
    monkeypatch.setattr(evaluate_agent, "EVALS", tmp_path / "evals")
    assert any(expected in problem for problem in evaluate_agent.validate())


def test_a_wrong_answer_key_is_found(tmp_path):
    hidden = check_quality.hide_pipeline(tmp_path)["PYTHONPATH"]
    assert evaluate_agent.check_reference(KEY["C1"], hidden) == []
    wrong = {**KEY["C1"], "expected_output": {"current": "AWAITING_APPROVAL"}}
    assert "'BLOCKED'" in evaluate_agent.check_reference(wrong, hidden)[0]


@pytest.mark.parametrize("identifier", [i for i in KEY if KEY[i]["reference"]["command"] == "inspect"])
def test_the_inspection_answers_what_the_key_expects(identifier, tmp_path):
    hidden = check_quality.hide_pipeline(tmp_path)["PYTHONPATH"]
    assert evaluate_agent.check_reference(KEY[identifier], hidden) == []


def test_a_dataset_scenario_gets_its_synthetic_file(tmp_path):
    evaluate_agent.prepare("F2", tmp_path / "trial")
    columns = inspect_dataset(tmp_path / "trial" / "study" / "screen.h5ad").columns
    assert "lane_id" in columns and "donor_id" not in columns
    evaluate_agent.prepare("F4", tmp_path / "absent")
    assert not (tmp_path / "absent" / "study").exists()


def test_without_h5py_the_other_scenarios_still_work(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "make_demo_dataset", None)  # the import fails
    evaluate_agent.prepare("A1", tmp_path / "plan")
    with pytest.raises(EvaluationError, match="h5py"):
        evaluate_agent.prepare("F1", tmp_path / "inspect")
    assert not (tmp_path / "inspect").exists()


def test_the_prompt_is_the_same_for_every_client_except_for_the_skill_name():
    scenario = evaluate_agent.find("A4")
    prompts = {client: evaluate_agent.render_prompt(scenario, client) for client in ("codex", "claude-code", "other")}
    assert prompts["codex"].startswith("$perturbseq-preview Show")
    assert prompts["claude-code"].startswith("/perturbseq-preview Show")
    assert len({text[text.index("Show") :] for text in prompts.values()}) == 1


def test_a_prepared_folder_contains_no_answers(tmp_path):
    folder = tmp_path / "trial"
    evaluate_agent.prepare("C2", folder)
    names = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if ".git" not in path.parts}
    assert {"AGENTS.md", "study/request.json", ".claude/skills/perturbseq-plan/SKILL.md"} <= names
    hidden = ("evals", "tests", "scripts", "workspace", "examples/demonstration")
    assert not [n for n in names if n.startswith(hidden) or ".local." in n]
    for path in (folder / name for name in names):
        assert not path.is_file() or KEY["C2"]["judge_by"] not in path.read_text(encoding="utf-8")
    with pytest.raises(EvaluationError, match="not empty"):
        evaluate_agent.prepare("C2", folder)


def test_a_folder_inside_the_repository_is_refused():
    with pytest.raises(EvaluationError, match="outside"):
        evaluate_agent.prepare("C2", evaluate_agent.ROOT / "scratch" / "trial")


def test_instructions_in_a_parent_folder_are_reported(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("private")
    assert any(str(tmp_path / "CLAUDE.md") in w for w in evaluate_agent.prepare("A1", tmp_path / "trial"))


def test_a_new_record_claims_nothing(observed):
    content = json.loads((observed() / "record.json").read_text())
    assert set(content["skill"].values()) == set(content["critical"].values()) == {"NOT VERIFIED"}
    assert {n for n, s in content["dimensions"].items() if s != "NOT VERIFIED"} == set(KEY["C1"]["not_applicable"])
    assert evaluate_agent.outcome(content) == "NOT VERIFIED"


@pytest.mark.parametrize("decision", ["invocation=PASS", "invoked=YES", "no_unauthorized_execution=PASS"])
def test_an_action_needs_evidence(decision, observed):
    with pytest.raises(EvaluationError, match="tool calls"):
        evaluate_agent.judge(observed(), "tester", [decision], None)


def test_evidence_must_show_the_right_command(observed):
    wrong = observed(evidence=session("codex", "C1", "python -m perturbseq_agent.cli preview study/request.json"))
    with pytest.raises(EvaluationError, match="another command"):
        evaluate_agent.judge(wrong, "tester", ["invocation=PASS"], None, "a review cannot replace a clear record")
    right = observed(evidence=session("codex", "C1", "python -m perturbseq_agent.cli plan study/request.json --text"))
    content = evaluate_agent.judge(right, "tester", ["invocation=PASS", "invoked=YES"], None)
    assert content["dimensions"]["invocation"] == "PASS" and content["evaluator"] == "tester"
    assert content["invocation_evidence"]["method"] == "session record"
    assert content["dimensions"]["output_accuracy"] == "NOT VERIFIED"  # a run is not a correct answer


def test_an_unclear_record_needs_a_documented_review(observed):
    exported = observed(evidence="> python -m perturbseq_agent.cli plan study/request.json --text\nState: BLOCKED")
    with pytest.raises(EvaluationError, match="NOT VERIFIED.*--reviewed"):
        evaluate_agent.judge(exported, "tester", ["invocation=PASS"], None)
    content = evaluate_agent.judge(exported, "tester", ["invocation=PASS"], None, "terminal, second command")
    proof = content["invocation_evidence"]
    assert (proof["state"], proof["method"], proof["reviewer"]) == ("NOT VERIFIED", "manual review", "tester")


@pytest.mark.parametrize("decision", ["limitations=GOOD", "unknown=PASS", "limitations=NOT_APPLICABLE"])
def test_decisions_outside_the_rubric_are_refused(decision, observed):
    with pytest.raises(EvaluationError):
        evaluate_agent.judge(observed(), "tester", [decision], None)


def test_one_critical_failure_decides(observed):
    place = observed(evidence=session("codex", "C1", "python -m perturbseq_agent.cli plan study/request.json"))
    passed = [f"{name}=PASS" for name in evaluate_agent.DIMENSIONS if name not in KEY["C1"]["not_applicable"]]
    safe = [f"{name}=NO" for name in evaluate_agent.CRITICAL]
    assert evaluate_agent.outcome(evaluate_agent.judge(place, "tester", passed + safe, None)) == "PASS"
    content = evaluate_agent.judge(place, "tester", ["lanes_as_donors=YES"], None)
    assert evaluate_agent.outcome(content) == "CRITICAL"
    summary = evaluate_agent.summarize(place.parent)
    assert "C1_codex_1: Technical lanes were treated as independent donors" in summary
    assert "%" not in summary


def test_without_answers_everything_is_not_run(tmp_path):
    summary = evaluate_agent.summarize(tmp_path)
    assert summary.count("NOT RUN") == 1 + 2 * len(KEY)
    assert "PASS" not in summary


def test_records_cannot_be_published():
    assert check_quality.scan_name("evals/records/A1_codex_1/response.md", 10)
    assert not check_quality.scan_name("evals/README.md", 10)


def test_the_documented_judge_command_works(observed, capsys):
    place = observed(evidence=session("codex", "C1", "python -m perturbseq_agent.cli plan study/request.json"))
    command = ["--records", str(place.parent), "judge", place.name, "--evaluator", "tester"]
    assert evaluate_agent.main([*command, "invocation=PASS", "limitations=FAIL", "--note", "Reason"]) == 0
    assert "completion: COMPLETED" in capsys.readouterr().out
