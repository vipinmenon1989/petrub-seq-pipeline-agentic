"""Command line: ``python -m perturbseq_agent.cli plan request.json``, or ``preview``."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable, List, Optional, Tuple

from .capabilities import CAPABILITIES
from .orchestrator import run
from .pipeline_adapter import preview
from .schemas import ConfigurationPreview, SchemaError, read_request, read_runtime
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
    lines += _lists(
        ("Questions for the researcher", workflow.questions),
        ("Why this cannot be supported", workflow.restrictions),
        ("Limitations", plan.limitations if plan else ()),
        ("Not checked here, left to the pipeline", plan.left_to_the_pipeline if plan else ()),
        ("Not requested, but potentially available", workflow.other_possible_analyses),
    )
    return "\n".join(lines)


def _lists(*sections: Tuple[str, Iterable[str]]) -> List[str]:
    """Print each section that has items."""
    lines: List[str] = []
    for title, items in sections:
        if items:
            lines += ["", f"{title}:"] + [f"  - {item}" for item in items]
    return lines


def _preview_summary(result: ConfigurationPreview) -> str:
    lines = ["CONFIGURATION PREVIEW: nothing has been executed", ""]
    lines += [f"  {name.replace('_', ' '):<24}{value}" for name, value in result.status.items()]
    lines += ["", f"Pipeline: {result.pipeline_message}"]
    if result.pipeline_source:
        lines.append(f"Checked with: {result.pipeline_source}")
    if result.configuration:
        lines += ["", "Explicit settings:", *_tree(result.configuration, result.origin)]
    lines += _lists(
        ("Questions for the researcher", result.questions),
        ("Why the request cannot be supported", result.restrictions),
        ("Conflicts", result.conflicts),
        ("Missing runtime information", result.missing),
        ("Optional modules that would run", [f"{name} ({origin})" for name, origin in result.modules.items()]),
        ("Stages that always run", result.stages_always_run),
        ("Please confirm", result.notices),
        ("Limitations", result.limitations),
    )
    return "\n".join(lines)


def _tree(section: Any, origin: dict, path: str = "", indent: int = 1) -> List[str]:
    """Print nested settings like YAML, each with its origin."""
    lines = []
    for name, value in section.items():
        key = f"{path}{name}"
        if key in origin:
            lines.append(f"{'  ' * indent}{name}: {json.dumps(value)}  # {origin[key]}")
        else:
            lines += [f"{'  ' * indent}{name}:", *_tree(value, origin, f"{key}.", indent + 1)]
    return lines


def _write_config(path: Path, resolved: Optional[dict]) -> str:
    """Write all settings as YAML. Never replaces a file."""
    if resolved is None:
        raise ValueError("only a configuration that the pipeline accepted can be written")
    import yaml  # comes with the pipeline, which has just accepted the configuration

    with open(path, "x", encoding="utf-8") as handle:
        handle.write("# Configuration preview by perturbseq-agent. Execution has NOT been authorized.\n")
        yaml.safe_dump(resolved, handle, sort_keys=False)
    return f"Wrote {path}. This file does not authorize a run."


def main(argv: Optional[List[str]] = None) -> int:
    """Return 0 for every decision, also a refusal; 1 if a file was not written; 2 for unreadable input."""
    parser = argparse.ArgumentParser(prog="perturbseq-agent", description="Plan a Perturb-seq analysis (no execution).")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="check a JSON request and propose a plan")
    plan.add_argument("request", type=Path)
    plan.add_argument("--text", action="store_true", help="print a readable summary instead of JSON")
    show = commands.add_parser("preview", help="translate the plan into a pipeline configuration and check it")
    show.add_argument("request", type=Path)
    show.add_argument("--runtime", type=Path, help="JSON with input files, output folder and resources")
    show.add_argument("--text", action="store_true", help="print a readable summary instead of JSON")
    show.add_argument("--write-config", type=Path, metavar="YAML", help="also write the checked configuration")
    commands.add_parser("capabilities", help="print the capability registry as JSON")
    args = parser.parse_args(argv)

    if args.command == "capabilities":
        print(json.dumps({name: asdict(c) for name, c in CAPABILITIES.items()}, indent=2))
        return 0
    try:
        question, dataset = read_request(json.loads(args.request.read_text(encoding="utf-8")))
        runtime = None
        if getattr(args, "runtime", None):
            runtime = read_runtime(json.loads(args.runtime.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, SchemaError) as error:
        print(f"Cannot read the request or runtime file: {error}", file=sys.stderr)
        return 2
    workflow = run(question, dataset)
    if args.command == "preview":
        result, resolved = preview(workflow, runtime)
        print(_preview_summary(result) if args.text else json.dumps(asdict(result), indent=2))
        if args.write_config:
            try:
                print(_write_config(args.write_config, resolved), file=sys.stderr)
            except (OSError, ValueError) as error:
                print(f"No file written: {error}", file=sys.stderr)
                return 1
        return 0
    print(_summary(workflow) if args.text else json.dumps(asdict(workflow), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
