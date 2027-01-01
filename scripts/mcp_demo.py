"""Talk to the MCP server as a client program does: over the real transport, without an AI model.

    python scripts/mcp_demo.py scratch/mcp_demo                     all steps, in a new folder
    python scripts/mcp_demo.py scratch/mcp_demo2 --show-messages    also the JSON-RPC messages, shortened

Needs the packages 'mcp' and 'h5py'. The dataset is synthetic. The interpretations come from a written conversation in
evals/conversations/, and a function plays the researcher. So this shows that the server works. It does not show that
Codex, Claude Code or another model would choose the right tools.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

import anyio
import make_demo_dataset
from mcp import Client, StdioServerParameters, stdio_client
from mcp.types import ElicitResult

ROOT = Path(__file__).resolve().parents[1]
SERVER = [sys.executable, "-m", "perturbseq_agent.cli", "mcp"]


def parameters(folder: Path, command: Optional[List[str]] = None) -> StdioServerParameters:
    """How a client starts the server. The process gets only the variables that are named here."""
    program, *options = command or SERVER
    options += ["--data-dir", str(folder / "data"), "--studies-dir", str(folder / "studies")]
    sources = [str(ROOT / part) for part in ("src", "workspace/perturbseq-pipeline/src")]
    path = os.environ.get("PYTHONPATH") or ("" if command else os.pathsep.join(sources))
    return StdioServerParameters(command=program, args=options, env={"PYTHONPATH": path} if path else None)


def turns(conversation: str) -> List[Dict[str, Any]]:
    """The steps of a written conversation. They were written by hand."""
    data = json.loads((ROOT / "evals" / "conversations" / f"{conversation}.json").read_text(encoding="utf-8"))
    return [dict(step["turn"]) for step in data["steps"]]


class Traced:
    """One direction of the connection. Prints each message that passes."""

    def __init__(self, stream: Any, arrow: str):
        self._stream, self._arrow = stream, arrow

    def _print(self, item: Any) -> Any:
        message = getattr(item, "message", None)
        if message is not None:
            text = message.model_dump_json(by_alias=True, exclude_none=True)
            print(f"    {self._arrow} {text[:700]}{f'... [{len(text):,} characters]' if len(text) > 700 else ''}")
        return item

    async def send(self, item: Any) -> None:
        await self._stream.send(self._print(item))

    async def receive(self) -> Any:
        return self._print(await self._stream.receive())

    def __aiter__(self) -> Traced:
        return self

    async def __anext__(self) -> Any:
        return self._print(await self._stream.__anext__())

    async def __aenter__(self) -> Traced:
        await self._stream.__aenter__()
        return self

    async def __aexit__(self, *details: Any) -> Any:
        return await self._stream.__aexit__(*details)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


@asynccontextmanager
async def traced(server: StdioServerParameters) -> AsyncIterator[Any]:
    async with stdio_client(server) as (read, write):
        yield Traced(read, "server -> client"), Traced(write, "client -> server")


class Researcher:
    """Plays the person who reads the form. In a real client, a dialog does this."""

    def __init__(self) -> None:
        self.answer: Dict[str, Any] = {}
        self.forms: List[str] = []

    async def __call__(self, _context: Any, form: Any) -> ElicitResult:
        self.forms.append(form.message)
        return ElicitResult(action="accept", content=self.answer)


def content(result: Any) -> Dict[str, Any]:
    """The structured result, or the coded error."""
    return json.loads(result.content[0].text) if result.is_error else result.structured_content


async def demonstrate(folder: Path, command: Optional[List[str]] = None, show: bool = False) -> Dict[str, Any]:
    """Run all steps. Returns the results, so that a test can compare them."""
    (folder / "data").mkdir(parents=True)
    make_demo_dataset.write(folder / "data" / "screen.h5ad")
    server, researcher = parameters(folder, command), Researcher()
    found: Dict[str, Any] = {}

    async with Client(traced(server) if show else server, elicitation_callback=researcher) as client:

        async def call(step: str, tool: str, *shown: str, **arguments: Any) -> Dict[str, Any]:
            print(f"\n{step}\n  call {tool}({', '.join(arguments)})")
            result = found[step] = content(await client.call_tool(tool, arguments))
            values = result.get("error", result)
            for name in (("code", "message", "status") if "error" in result else ()) or shown:
                if name in values:
                    print(f"  {name}: {json.dumps(values[name], ensure_ascii=False)[:300]}")
            return result

        print(f"1. Connected. Protocol {client.protocol_version}, server {client.server_info.name}")
        tools = (await client.list_tools()).tools
        found["tools"] = [tool.name for tool in tools]
        print("\n2. Tools")
        for tool in tools:
            print(f"  {tool.name:<32}{tool.title}")

        await call("3. Inspect the dataset", "inspect_dataset", "n_cells", "control_labels", path="screen.h5ad")
        start, columns, *_ = turns("changed_decision")
        study = {"study": "gene_a"}
        await call("4. Start the study", "propose_interpretation", "status", "open_questions", **study, **start)
        await call(
            *("5. Add the dataset and its columns", "propose_interpretation", "status", "cells"),
            **{**study, **columns, "dataset": "screen.h5ad"},
        )
        await call("6. Ask for a plan too early", "generate_analysis_plan", **study)
        researcher.answer = {"agree": False, "change": "Wait, are the donors really independent?"}
        await call("7. The researcher objects", "confirm_study_design", "outcome", "status", "confirmed", **study)
        researcher.answer = {"agree": True}
        await call("8. The researcher agrees", "confirm_study_design", "outcome", "status", **study)
        print("  The form began with: " + researcher.forms[-1].splitlines()[0])
        await call("9. Plan", "generate_analysis_plan", "status", "execution", **study)
        runtime = {
            "outputs": {"run.name": "demo", "run.outdir": "results/demo"},
            "resources": {"compute.n_jobs": 4},
        }
        await call("10. Preview", "preview_configuration", "status", "pipeline_message", **study, runtime=runtime)

        open_unit = {name: value for name, value in columns["fields"].items() if "donor" not in json.dumps(value)}
        open_unit.pop("columns.donor_id", None)
        fields = {**start["fields"], **open_unit}
        await call(
            *("11. Missing experimental unit", "propose_interpretation", "status", "open_questions"),
            **{"study": "no_unit", "question": start["question"], "fields": fields, "dataset": "screen.h5ad"},
        )
        await call("12. Path outside the approved folder", "inspect_dataset", path="../../secrets.h5ad")
        unsupported = turns("unsupported_analysis")[0]
        await call(
            *("13. Unsupported analysis", "propose_interpretation", "status", "restrictions"),
            **{"study": "velocity", **unsupported},
        )
    print("\n14. Connection closed, server stopped")
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Show the MCP server with a program as client. No AI model takes part."
    )
    parser.add_argument("folder", type=Path, help="a new folder for the synthetic dataset and the study records")
    parser.add_argument("--show-messages", action="store_true", help="print the JSON-RPC messages, shortened")
    parser.add_argument("--server", nargs="+", metavar="COMMAND", help="another start command, without the folders")
    options = parser.parse_args()
    if options.folder.exists():
        sys.exit(f"{options.folder} exists. Choose a new folder")
    anyio.run(demonstrate, options.folder.resolve(), options.server, options.show_messages)
