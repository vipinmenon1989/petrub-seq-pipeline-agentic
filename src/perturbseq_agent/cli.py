"""Command line: ``python -m perturbseq_agent.cli plan request.json``."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from .capabilities import CAPABILITIES
from .orchestrator import run
from .schemas import SchemaError, read_request
from .state import WorkflowState


def _summary(workflow: WorkflowState) -> str:
    """The same result as the JSON output, for reading."""
    states = [t.source.value for t in workflow.history] + [workflow.current.value]
    lines = [f"State: {workflow.current.value}", f"Path:  {' > '.join(states)}"]
    plan = workflow.plan
    if plan:
        lines += ["", plan.status, f"Experimental unit: {plan.experimental_unit or 'none'}", "", "Steps:"]
        lines += [f"  {i}. {s.capability} ({s.evidence_level})" for i, s in enumerate(plan.steps, 1)]
        lines += ["", "Pipeline settings:"]
        lines += [f"  {key} = {json.dumps(value)}" for key, value in plan.pipeline_settings.items()]
    for title, items in (
        ("Questions for the researcher", workflow.questions),
        ("Why this cannot be supported", workflow.restrictions),
        ("Limitations", plan.limitations if plan else ()),
        ("Not checked here, left to the pipeline", plan.left_to_the_pipeline if plan else ()),
        ("Not requested, but potentially available", workflow.other_possible_analyses),
    ):
        if items:
            lines += ["", f"{title}:"] + [f"  - {item}" for item in items]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    """Return 0 for every decision, also a refusal, and 2 for unreadable input."""
    parser = argparse.ArgumentParser(prog="perturbseq-agent", description="Plan a Perturb-seq analysis (no execution).")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="check a JSON request and propose a plan")
    plan.add_argument("request", type=Path)
    plan.add_argument("--text", action="store_true", help="print a readable summary instead of JSON")
    commands.add_parser("capabilities", help="print the capability registry as JSON")
    args = parser.parse_args(argv)

    if args.command == "capabilities":
        print(json.dumps({name: asdict(c) for name, c in CAPABILITIES.items()}, indent=2))
        return 0
    try:
        question, dataset = read_request(json.loads(args.request.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, SchemaError) as error:
        print(f"Cannot read the request: {error}", file=sys.stderr)
        return 2
    workflow = run(question, dataset)
    print(_summary(workflow) if args.text else json.dumps(asdict(workflow), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
