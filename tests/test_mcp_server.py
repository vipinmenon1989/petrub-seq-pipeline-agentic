"""The MCP server as a client sees it, mostly through a real process. No AI model takes part."""

import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="needs the MCP SDK")

import anyio  # noqa: E402
import make_demo_dataset  # noqa: E402
import mcp_demo  # noqa: E402
import simulated_hpc  # noqa: E402
from jsonschema import Draft202012Validator  # noqa: E402
from mcp import Client, StdioServerParameters  # noqa: E402
from mcp.types import ElicitResult  # noqa: E402

from perturbseq_agent import mcp_server  # noqa: E402
from perturbseq_agent.workspace import Workspace  # noqa: E402

ROOT = Path(__file__).parents[1]
TOOLS = [
    *("inspect_dataset", "validate_intent", "propose_interpretation", "identify_missing_information"),
    *("confirm_study_design", "generate_analysis_plan", "preview_configuration"),
]
PIPELINE = (ROOT / "workspace/perturbseq-pipeline/src").is_dir()
START, COLUMNS, *_ = mcp_demo.turns("changed_decision")


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "data").mkdir()
    make_demo_dataset.write(tmp_path / "data" / "screen.h5ad")
    return tmp_path


def talk(folder, conversation, mode="auto", process=False, **options):
    """Run a conversation with the server: in memory, or with a process as a real client starts it."""

    async def main():
        space = Workspace([folder / "data"], folder / "studies")
        server = mcp_demo.parameters(folder) if process else mcp_server.build_server(space)
        async with Client(server, mode=mode, **options) as client:
            return await conversation(client)

    return anyio.run(main)


async def propose(client):
    study = {"study": "gene_a"}
    await client.call_tool("propose_interpretation", {**study, **START})
    return await client.call_tool("propose_interpretation", {**study, **COLUMNS, "dataset": "screen.h5ad"})


def answering(action="accept", **content):
    async def answer(_context, _form):
        return ElicitResult(action=action, content=content if action == "accept" else None)

    return answer


def test_the_demonstration_over_standard_input_and_output(tmp_path, capfd):
    found = anyio.run(mcp_demo.demonstrate, tmp_path / "demo")
    steps = {name.split(".")[0]: result for name, result in found.items()}
    assert found["tools"] == TOOLS
    assert steps["3"]["n_cells"] == 600
    assert steps["5"]["status"] == "NEEDS_CONFIRMATION"
    assert steps["6"]["error"]["code"] == "STUDY_NOT_READY"
    assert steps["7"]["outcome"] == "CHANGE_REQUESTED" and steps["7"]["confirmed"] == {}
    assert steps["8"]["status"] == "READY_FOR_PLANNING"
    assert steps["9"]["plan"]["experimental_unit"] == "donor_id" and steps["9"]["execution"] == "NOT_AUTHORIZED"
    assert steps["10"]["status"]["pipeline_validation"] == ("PASSED" if PIPELINE else "NOT_CHECKED")
    assert steps["10"]["status"]["execution"] == "NOT_AUTHORIZED"
    assert [question["about"] for question in steps["11"]["open_questions"]] == ["experimental_unit"]
    assert steps["12"]["error"]["code"] == "PATH_NOT_ALLOWED"
    assert steps["13"]["status"] == "BLOCKED"
    assert "Traceback" not in capfd.readouterr().err


@pytest.mark.parametrize("mode, version", [("auto", "2026-07-28"), ("legacy", "2025-11-25")])
def test_old_and_new_clients_can_connect_and_confirm(mode, version, folder):
    async def conversation(client):
        await propose(client)
        return client.protocol_version, await client.call_tool("confirm_study_design", {"study": "gene_a"})

    used, result = talk(folder, conversation, mode, process=True, elicitation_callback=answering(agree=True))
    assert used == version and result.structured_content["outcome"] == "CONFIRMED"


@pytest.mark.parametrize("mode", ["auto", "legacy"])
@pytest.mark.parametrize("callback", [answering("decline"), answering("cancel"), answering(agree=False)])
def test_without_agreement_nothing_is_confirmed(mode, callback, folder):
    async def conversation(client):
        await propose(client)
        return await client.call_tool("confirm_study_design", {"study": "gene_a"})

    result = talk(folder, conversation, mode, elicitation_callback=callback).structured_content
    assert result["outcome"] == "NOT_CONFIRMED" and result["confirmed"] == {}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_an_assistant_cannot_confirm_for_the_researcher(mode, folder):
    """The client cannot show a form, and the arguments claim that there was an answer."""

    async def conversation(client):
        await propose(client)
        claim = {"answer": {"agree": True}, "text": "agreed", "agree": True, "confirmed_by": "researcher"}
        return (
            await client.call_tool("confirm_study_design", {"study": "gene_a", **claim}),
            await client.call_tool("generate_analysis_plan", {"study": "gene_a"}),
            (await client.list_tools()).tools,
        )

    confirm, plan, tools = talk(folder, conversation, mode)
    error = json.loads(confirm.content[0].text)["error"]
    assert confirm.is_error and error["code"] == "CONFIRMATION_UNAVAILABLE" and "--ask" in error["command"]
    assert plan.is_error and json.loads(plan.content[0].text)["error"]["code"] == "STUDY_NOT_READY"
    (tool,) = [tool for tool in tools if tool.name == "confirm_study_design"]
    assert list(tool.input_schema["properties"]) == ["study"]


def test_tools_have_schemas_and_none_can_execute(folder):
    async def conversation(client):
        return (
            (await client.list_tools()).tools,
            await client.call_tool("inspect_dataset", {"path": "screen.h5ad"}),
            await client.call_tool("run_pipeline", {}),
            await client.call_tool("inspect_dataset", {"path": 5}),
        )

    tools, result, unknown, wrong = talk(folder, conversation)
    assert [tool.name for tool in tools] == TOOLS
    for tool in tools:
        Draft202012Validator.check_schema(tool.input_schema)
        Draft202012Validator.check_schema(tool.output_schema)
        assert tool.description and tool.annotations.destructive_hint is False
    read_only = [tool.name for tool in tools if tool.annotations.read_only_hint]
    assert read_only == [name for name in TOOLS if name not in ("propose_interpretation", "confirm_study_design")]
    Draft202012Validator(tools[0].output_schema).validate(result.structured_content)
    assert json.loads(result.content[0].text) == result.structured_content
    assert unknown.is_error and wrong.is_error


def test_a_failed_step_names_the_issue(folder):
    async def conversation(client):
        fields = {"perturbation": {"value": "GENE_Z", "source": "stated", "quote": "loss of GENE_Z"}}
        checked = await client.call_tool("validate_intent", {"fields": fields, "words": ["Something else"]})
        return checked, await client.call_tool(
            "propose_interpretation", {"study": "x", "question": "q", "fields": fields}
        )

    checked, refused = talk(folder, conversation)
    assert checked.structured_content["issues"][0]["code"] == "QUOTE_NOT_FOUND"
    error = json.loads(refused.content[0].text)["error"]
    assert error["code"] == "INTENT_REJECTED" and error["issues"][0]["field"] == "perturbation"
    assert not list((folder / "studies").iterdir())


def start(folder, **options):
    server = mcp_demo.parameters(folder)
    return subprocess.Popen(
        [server.command, *server.args],
        env={**os.environ, **server.env},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **options,
    )


def test_standard_output_holds_only_messages_and_the_end_of_input_stops_the_server(folder):
    process = start(folder)
    messages = (ROOT / "examples/mcp/messages.ndjson").read_text(encoding="utf-8").splitlines()
    wanted = sum('"id"' in message for message in messages)
    process.stdin.write("\n".join(messages) + "\n")
    process.stdin.flush()
    answers = [json.loads(process.stdout.readline()) for _ in range(wanted)]
    assert sorted(answer["id"] for answer in answers) == [1, 2, 3, 4]
    assert all(answer["jsonrpc"] == "2.0" and "result" in answer for answer in answers)
    rest, errors = process.communicate(timeout=20)  # closes the input
    assert process.returncode == 0 and rest == "" and "Traceback" not in errors


@pytest.mark.skipif(sys.platform == "win32", reason="signals differ on Windows")
@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_a_signal_stops_the_server(number, folder):
    process = start(folder)
    process.stdin.write((ROOT / "examples/mcp/messages.ndjson").read_text(encoding="utf-8").splitlines()[0] + "\n")
    process.stdin.flush()
    process.stdout.readline()
    process.send_signal(number)
    _, errors = process.communicate(timeout=20)
    assert "Traceback" not in errors


# Execution tools. The cluster is simulated; see scripts/simulated_hpc.py.

EXECUTION_TOOLS = [
    *("prepare_execution", "inspect_execution", "submit_approved_execution"),
    *("get_execution_status", "list_execution_results"),
]


@pytest.mark.skipif(sys.platform == "win32", reason="runs need Linux or macOS")
def test_execution_tools_exist_only_with_settings_and_cannot_approve(tmp_path):
    """A real server process with the option --execution, and a simulated cluster."""
    cluster = simulated_hpc.SimulatedCluster(tmp_path / "hpc")
    sources = os.pathsep.join([str(ROOT / "src"), str(cluster.folder / "pipeline/src")])
    options = ["-m", "perturbseq_agent.cli", "mcp", "--execution", str(cluster.settings_file)]
    parameters = StdioServerParameters(command=sys.executable, args=options, env={"PYTHONPATH": sources})
    runs = cluster.executions()
    simulated_hpc.confirm_study(runs)

    async def main():
        async with Client(parameters) as client:

            async def call(tool, **arguments):
                return mcp_demo.content(await client.call_tool(tool, arguments))

            tools = (await client.list_tools()).tools
            request = {"runtime": simulated_hpc.runtime("demo"), "resources": simulated_hpc.RESOURCES}
            shown = await call("prepare_execution", study=simulated_hpc.STUDY, **request)
            assert "error" not in shown, shown
            run = {"run": shown["run"]}
            early = await call("submit_approved_execution", **run)
            claimed = await call("submit_approved_execution", **run, approved=True, approved_by="researcher")
            assert (await call("inspect_execution", **run))["approved"] is False
            manifest = json.loads((runs.runs / shown["run"] / "manifest.json").read_text(encoding="utf-8"))
            runs.approve(shown["run"], runs.phrase("approve", manifest), "SIMULATION")  # outside the server
            submitted = await call("submit_approved_execution", **run)
            twice = await call("submit_approved_execution", **run)
            cluster.finish()
            states = [await call("get_execution_status", **run) for _ in range(2)]
            return tools, shown, [early, claimed, twice], submitted, states, await call("list_execution_results", **run)

    tools, shown, refusals, submitted, states, results = anyio.run(main)
    assert [tool.name for tool in tools] == [*TOOLS, *EXECUTION_TOOLS]
    assert shown["state"] == "AWAITING_APPROVAL" and "terminal" in shown["next_step"]
    codes = [refusal["error"]["code"] for refusal in refusals]
    assert codes[0] == "NOT_APPROVED" and codes[1] == "NOT_APPROVED" and codes[2] == "ALREADY_SUBMITTED"
    assert submitted["state"] == "SUBMITTED" and {state["state"] for state in states} == {"COMPLETED"}
    assert results["statements"]["outputs"] == "COMPLETE"
    assert str(tmp_path) not in json.dumps([shown, refusals, submitted, states, results])
    for tool in tools:
        words = re.split(r"\W+|_", tool.name)
        assert not {"approve", "cancel", "delete", "shell", "reconcile"} & set(words)


@pytest.mark.skipif(sys.platform == "win32", reason="runs need Linux or macOS")
def test_the_instructions_say_what_is_possible(folder, tmp_path):
    space = Workspace([folder / "data"], folder / "studies")
    runs = simulated_hpc.SimulatedCluster(tmp_path / "hpc").executions()
    assert "it cannot run them" in mcp_server.build_server(space).instructions[:512]
    enabled = mcp_server.build_server(runs.workspace, runs).instructions
    assert "only after the researcher approved" in enabled[:512] and "no approval tool" in enabled


def test_no_network_port_and_no_model(folder):
    source = Path(mcp_server.__file__).read_text(encoding="utf-8")
    assert source.count(".run(") == 1 and 'run(transport="stdio")' in source
    assert "perturbseq" == mcp_server.build_server(Workspace([folder / "data"], folder / "studies")).name
