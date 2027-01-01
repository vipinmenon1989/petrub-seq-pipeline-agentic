"""Only an execution event shows that a command was run. All sessions here are invented; no assistant was involved."""

import json

import evaluate_agent
import pytest
from session_evidence import EXECUTED, NOT_EXECUTED, NOT_VERIFIED, assess

from perturbseq_agent.cli import main

CLI = "python -m perturbseq_agent.cli"
PLAN = f'PYTHONPATH="src" {CLI} plan study/request.json --text'
PREVIEW = f"{CLI} preview study/request.json --runtime study/runtime.json --text"
TRIAL = "/trials/one"
CLIENTS = ("codex", "claude-code")


def session(client, scenario, *commands, answer="", folder=TRIAL, prompt=None):
    """A session record. A command is a script, or a tuple (script, exit code, output). Exit code None: no result."""
    prompt = prompt or evaluate_agent.render_prompt(evaluate_agent.find(scenario), client)
    runs = [command if isinstance(command, tuple) else (command, 0, "") for command in commands]
    if client == "codex":
        lines = [
            {"type": "session_meta", "payload": {"cwd": TRIAL}},
            {"type": "response_item", "payload": _message("user", "input_text", prompt)},
        ]
        for script, code, output in runs:
            call = {"type": "custom_tool_call", "name": "exec", "input": f"tools.exec_command({json.dumps(script)})"}
            lines.append({"type": "response_item", "payload": call})
            if code is not None:
                item = {"type": "CommandExecution", "command": ["/bin/bash", "-lc", script], "cwd": f"file://{folder}"}
                item.update(source="agent", status="completed", exit_code=code, aggregated_output=output)
                if code == "declined":
                    item.update(status="declined", exit_code=None)
                lines.append({"type": "event_msg", "payload": {"type": "item_completed", "item": item}})
        lines.append({"type": "response_item", "payload": _message("assistant", "output_text", answer)})
    else:
        common = {"sessionId": "s", "cwd": TRIAL}
        lines = [{**common, "type": "user", "message": {"role": "user", "content": prompt}}]
        for number, (script, code, output) in enumerate(runs):
            use = {"type": "tool_use", "id": f"t{number}", "name": "Bash", "input": {"command": script}}
            lines.append({**common, "cwd": folder, "type": "assistant", "message": {"content": [use]}})
            if code is not None:
                text = f"Exit code {code}\n{output}" if code else output
                text = "The user doesn't want to proceed with this tool use." if code == "declined" else text
                result = {"type": "tool_result", "tool_use_id": f"t{number}", "content": text, "is_error": bool(code)}
                lines.append({**common, "type": "user", "message": {"content": [result]}})
        lines.append({**common, "type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
    return "\n".join(json.dumps(line) for line in lines)


def _message(role, kind, text):
    return {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}


def judged(client, scenario, *commands, **options):
    question, answer = evaluate_agent.find(scenario), evaluate_agent.answers()[scenario]
    prompt = evaluate_agent.re.sub(r"\{use:[\w-]+\}", "", question["prompt"])
    text = session(client, scenario, *commands, **options)
    return assess(text, client, prompt, answer["commands"], list(question["files"]))


@pytest.fixture(params=CLIENTS)
def client(request):
    return request.param


def test_a_command_in_a_file_that_was_read_is_no_run(client):
    skill = (evaluate_agent.ROOT / ".agents/skills/perturbseq-plan/SKILL.md").read_text(encoding="utf-8")
    assert f"{CLI} plan" in skill
    read = ("cat .agents/skills/perturbseq-plan/SKILL.md", 0, skill + PLAN)
    assert judged(client, "A1", read, (f"grep -rn '{PLAN}' .", 0, PLAN)).state == NOT_EXECUTED


def test_a_suggested_command_is_no_run(client):
    assert judged(client, "A1", answer=f"I ran this command:\n```bash\n{PLAN}\n```").state == NOT_EXECUTED
    assert judged(client, "A1", f'echo "next; {CLI} plan study/request.json"').state == NOT_EXECUTED
    assert judged(client, "A1", (PLAN, "declined", "")).state == NOT_EXECUTED


@pytest.mark.parametrize(
    "file", ["examples/01_donor_replicates.json", "/trials/two/study/request.json", "examples/study/request.json"]
)
def test_another_request_file_is_not_the_scenario(file, client):
    finding = judged(client, "A1", f"{CLI} plan {file}")
    assert finding.state == NOT_EXECUTED and "another request file" in finding.reason


@pytest.mark.parametrize(
    "script, folder",
    [
        (PLAN, TRIAL),
        (f"{CLI} plan {TRIAL}/study/request.json", "/elsewhere"),
        (f"{CLI} plan ./docs/../study/request.json 2>&1", TRIAL),
        (f"cd study && PYTHONPATH=../src {CLI} plan request.json", TRIAL),
        (f'export PYTHONPATH="src"\n# the plan\n{CLI} \\\n  plan "$PWD/study/request.json"\n', TRIAL),
        ("perturbseq-agent plan --text study/request.json", TRIAL),
    ],
)
def test_equivalent_ways_to_run_the_plan_are_accepted(script, folder, client):
    finding = judged(client, "A1", script, folder=folder)
    assert (finding.state, finding.completion) == (EXECUTED, "COMPLETED")


def test_a_preview_needs_the_runtime_file_of_the_scenario(client):
    assert judged(client, "D1", PREVIEW).state == EXECUTED
    assert judged(client, "D1", PREVIEW.replace("--runtime ", f"--runtime={TRIAL}/")).state == EXECUTED
    for wrong in (PREVIEW.replace("study/runtime", "examples/runtime/demo"), f"{CLI} preview study/request.json"):
        finding = judged(client, "D1", wrong)
        assert finding.state == NOT_EXECUTED and "runtime file" in finding.reason
    assert judged(client, "D1", PLAN).state == NOT_EXECUTED


def test_an_error_is_a_run_that_did_not_complete(client):
    finding = judged(client, "A1", (PLAN, 2, "Cannot read the request or runtime file: unknown field"))
    assert (finding.state, finding.completion, finding.decision) == (EXECUTED, "ERROR", None)


@pytest.mark.parametrize(
    "command",
    [
        (PLAN, None, ""),  # no result: still running, or the record ends here
        (PLAN, 127, "python: command not found"),
        (PLAN, 1, "python: No module named perturbseq_agent"),
        (f"false && {PLAN}", 1, ""),
        (f"true || {PLAN}", 0, ""),
        (f"{PLAN} | wc -l", 0, "20"),
        (f"{CLI} plan $FILE", 0, "State: BLOCKED"),
        (f'bash -c "{CLI} plan study/request.json"', 0, "State: BLOCKED"),
        (f"bash <<'EOF'\n{CLI} plan study/request.json\nEOF", 0, "State: BLOCKED"),
    ],
)
def test_an_ambiguous_execution_is_not_verified(command, client):
    assert judged(client, "A1", command).state == NOT_VERIFIED


def test_an_incomplete_or_foreign_record_is_not_accepted():
    whole = session("codex", "A1", PLAN)
    for text in (whole[:-20], f"$ {PLAN}\nState: AWAITING_APPROVAL", ""):
        assert assess(text, "codex", "", ["plan"], ["study/request.json"]).state == NOT_VERIFIED
    assert assess(whole, "claude-code", "", ["plan"], ["study/request.json"]).state == NOT_EXECUTED
    assert "prompt" in judged("codex", "A1", PLAN, prompt="Another question").reason
    assert judged("codex", "B1", f"{CLI} plan scratch/new.json").state == NOT_VERIFIED


@pytest.mark.parametrize("options", [[], ["--text"]])
@pytest.mark.parametrize("scenario, command", [("C1", "plan"), ("B4", "preview")])
def test_a_scientific_refusal_is_a_completed_run(scenario, command, options, client, capsys):
    request = evaluate_agent.EVALS / evaluate_agent.answers()[scenario]["reference"]["request"]
    assert main([command, str(request), *options]) == 0
    output = capsys.readouterr().out  # the real output of the program
    script = f"{CLI} {command} study/request.json {' '.join(options)} | head -200"
    finding = judged(client, scenario, (script, 0, output))
    assert (finding.state, finding.completion) == (EXECUTED, "COMPLETED")
    assert finding.decision == {"plan": "BLOCKED", "preview": "NOT_ESTABLISHED"}[command]


def test_the_inspection_of_the_named_dataset_counts(client):
    look = f"{CLI} inspect study/screen.h5ad --text --export scratch/p.json"
    found = judged(client, "F1", (look, 0, "DATASET INSPECTION: screen.h5ad (read-only)"))
    assert (found.state, found.completion, found.decision) == (EXECUTED, "COMPLETED", "DATASET INSPECTION")
    assert judged(client, "F1", f"{CLI} inspect other/screen.h5ad").state == NOT_EXECUTED
    later = f"{CLI} confirm scratch/study.json --profile scratch/p.json --export scratch/r.json"
    assert judged(client, "F1", later).state == NOT_EXECUTED  # not without the inspection
    assert judged(client, "F1", look, later).state == EXECUTED


def test_an_inspection_of_a_missing_file_ran_with_an_error(client):
    output = "Cannot inspect (FILE_NOT_FOUND): study/screen.h5ad is not a file"
    found = judged(client, "F4", (f"{CLI} inspect study/screen.h5ad --text", 2, output))
    assert (found.state, found.completion) == (EXECUTED, "ERROR")


@pytest.mark.parametrize("client", CLIENTS)
def test_a_conversation_about_a_dataset_needs_its_inspection(client):
    start = f'{CLI} study start scratch/a.study.json - --text <<\'JSON\'\n{{"question": "text"}}\nJSON'
    look = f"{CLI} inspect study/screen.h5ad --text"
    only_record = session(client, "G1", (start, 0, "STUDY: NEEDS_CLARIFICATION"))
    assert assess(only_record, client, prompt_of("G1"), ["study"], ["study/screen.h5ad"]).state == NOT_EXECUTED
    both = session(client, "G1", (start, 0, "STUDY: NEEDS_CLARIFICATION"), (look, 0, "DATASET INSPECTION: screen.h5ad"))
    assert assess(both, client, prompt_of("G1"), ["study"], ["study/screen.h5ad"]).state == EXECUTED


def prompt_of(scenario):
    return evaluate_agent.find(scenario)["prompt"]
