"""Command line: ``python -m perturbseq_agent.cli plan request.json``; ``--help`` lists the other commands."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, List, Optional

from .capabilities import CAPABILITIES
from .confirmation import confirm, read_profile, read_study
from .inspection_text import confirmation_text, profile_text, sections
from .inspector import InspectionError, inspect_dataset
from .intent import IntentError, interpretation_schema
from .orchestrator import run
from .pipeline_adapter import preview
from .schemas import ConfigurationPreview, SchemaError, read_request, read_runtime
from .state import WorkflowState
from .study import TERMINAL, StudyRecord, confirm_decisions, planning_request, propose, read_record, refreshed
from .study import start_study
from .study_text import confirmation_form, study_text
from .workspace import RECORD_SUFFIX, Workspace, save_private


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
    lines += sections(
        ("Questions for the researcher", workflow.questions),
        ("Why this cannot be supported", workflow.restrictions),
        ("Limitations", plan.limitations if plan else ()),
        ("Not checked here, left to the pipeline", plan.left_to_the_pipeline if plan else ()),
        ("Not requested, but potentially available", workflow.other_possible_analyses),
    )
    return "\n".join(lines)


def _preview_summary(result: ConfigurationPreview) -> str:
    lines = ["CONFIGURATION PREVIEW: nothing has been executed", ""]
    lines += [f"  {name.replace('_', ' '):<24}{value}" for name, value in result.status.items()]
    lines += ["", f"Pipeline: {result.pipeline_message}"]
    if result.pipeline_source:
        lines.append(f"Checked with: {result.pipeline_source}")
    if result.configuration:
        lines += ["", "Explicit settings:", *_tree(result.configuration, result.origin)]
    lines += sections(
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


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_dataset(args: argparse.Namespace) -> int:
    """The commands that read a real file. They write nothing unless --export names a new file."""
    try:
        if args.command == "inspect":
            profile = inspect_dataset(args.dataset)
            data, text = asdict(profile), profile_text(profile)
        else:
            result = confirm(*read_study(_read_json(args.study)), read_profile(_read_json(args.profile)), args.dataset)
            data, text = result.as_request(), confirmation_text(result)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, SchemaError, InspectionError) as error:
        code = getattr(error, "code", "INVALID_INPUT" if isinstance(error, ValueError) else "FILE_NOT_READABLE")
        if not args.text:  # a program that reads the JSON output also gets the error as JSON
            print(json.dumps({"error": {"code": code, "message": str(error)}}, indent=2))
        print(f"Cannot {args.command} ({code}): {error}", file=sys.stderr)
        return 2
    content = json.dumps(data, indent=2, ensure_ascii=False)
    print(text if args.text else content)
    if args.export:
        try:
            with open(args.export, "x", encoding="utf-8") as handle:
                handle.write(content + "\n")
        except OSError as error:
            print(f"No file written: {error}", file=sys.stderr)
            return 1
        print(f"Wrote {args.export}", file=sys.stderr)
    return 0


def _asked(record: StudyRecord, profile: Any) -> StudyRecord:
    """Ask the person at the terminal. An assistant that runs commands normally has none."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SchemaError("--ask needs a terminal with a person. Without it, give the answer as JSON")
    record = refreshed(record, profile)
    names = list(dict.fromkeys([*record.proposals, *record.reviews]))
    if not names:
        raise SchemaError("there is nothing to confirm")
    print(confirmation_form(record))
    words = input("\nType 'yes' to confirm all values, or write what is wrong: ").strip()
    if words.lower() == "yes":
        return confirm_decisions(record, {"message": words, "accept": names}, profile, via=TERMINAL)
    if not words:
        raise SchemaError("there was no answer")
    print("Nothing was confirmed. Your words are stored for the next proposal.\n")
    return propose(record, {"message": words}, profile)


def _serve(args: argparse.Namespace) -> int:
    """Start the MCP server and stay until the client closes the connection. Prints nothing to standard output."""
    try:
        from .mcp_server import serve
    except ImportError as error:
        print(f"Cannot start the server (MISSING_DEPENDENCY): {error}. See the README.", file=sys.stderr)
        return 2
    try:
        workspace = Workspace(args.data_dir, args.studies_dir)
    except (OSError, ValueError) as error:
        print(f"Cannot start the server: {error}", file=sys.stderr)
        return 2
    return serve(workspace)


def _change_study(args: argparse.Namespace) -> StudyRecord:
    """Read the record and the turn, call one function of ``study.py``, and save the result if it was accepted."""
    if args.action == "start":
        if not args.record.name.endswith(RECORD_SUFFIX):
            raise SchemaError(f"the name of a study record must end with {RECORD_SUFFIX!r}, so that Git ignores it")
        if args.record.exists():
            raise FileExistsError(f"{args.record} exists. Use 'study show' to continue it, or choose a new name")
        record = None
    else:
        record = read_record(_read_json(args.record))
    path = getattr(args, "profile", None)
    path = str(path.resolve()) if path else None
    known = path or (record.dataset["profile"] if record and record.dataset else None)
    profile = read_profile(_read_json(Path(known))) if known else None
    if args.action in ("show", "request"):
        if args.action == "request":
            args.content = planning_request(record, profile)
        return refreshed(record, profile)
    if args.action == "confirm" and args.ask:
        record = _asked(record, profile)
        save_private(asdict(record), args.record)
        return record
    if args.turn is None:
        raise SchemaError("give the answer as a JSON file, as '-' for standard input, or use --ask")
    turn = json.loads(sys.stdin.read()) if str(args.turn) == "-" else _read_json(args.turn)
    if args.action == "confirm":
        record = confirm_decisions(record, turn, profile)
    elif args.action == "propose":
        record = propose(record, turn, profile, path)
    else:
        if not isinstance(turn, dict):
            raise SchemaError("a turn must be a JSON object")
        rest = {name: value for name, value in turn.items() if name != "question"}
        record = start_study(turn.get("question"), rest, profile, path)
    save_private(asdict(record), args.record)
    return record


def _study(args: argparse.Namespace) -> int:
    """The conversation record. Writes only the record itself, and the request if --export names a new file."""
    if args.action == "schema":
        print(json.dumps(interpretation_schema(), indent=2))
        return 0
    try:
        record = _change_study(args)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, SchemaError, InspectionError) as error:
        code = getattr(error, "code", "INVALID_INPUT" if isinstance(error, ValueError) else "FILE_NOT_USABLE")
        issues = [asdict(issue) for issue in error.issues] if isinstance(error, IntentError) else []
        if not args.text:
            print(json.dumps({"error": {"code": code, "message": str(error), "issues": issues}}, indent=2))
        print(f"Cannot {args.action} the study ({code}), nothing was changed: {error}", file=sys.stderr)
        return 2
    if args.action != "request":
        print(study_text(record) if args.text else json.dumps(asdict(record), indent=2, ensure_ascii=False))
        return 0
    content = json.dumps(args.content, indent=2, ensure_ascii=False)
    try:
        with open(args.export, "x", encoding="utf-8") as handle:
            handle.write(content + "\n")
    except OSError as error:
        print(f"No file written: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {args.export}, the input of 'plan' and 'preview'. Nothing was run." if args.text else content)
    return 0


def _add_study_commands(commands: Any) -> None:
    study = commands.add_parser("study", help="keep the record of a conversation about a biological question")
    actions = study.add_subparsers(dest="action", required=True)
    for name, text in {
        "start": "create a record from the question, as JSON with 'question', 'fields' and 'questions'",
        "propose": "check and add an interpretation, as JSON with 'message', 'fields' and 'questions'",
        "confirm": "apply an answer of the researcher, as JSON with 'message' and 'accept', 'set' or 'withdraw'",
        "show": "print the present state, to resume a study",
        "request": "write the input of 'plan', when everything is confirmed",
    }.items():
        action = actions.add_parser(name, help=text)
        action.add_argument("record", type=Path, help=f"the study record, *{RECORD_SUFFIX}")
        if name in ("start", "propose", "confirm"):
            count = "?" if name == "confirm" else None
            action.add_argument("turn", type=Path, nargs=count, help="JSON file, or '-' for standard input")
        if name == "confirm":
            action.add_argument("--ask", action="store_true", help="ask the person at this terminal instead")
        if name in ("start", "propose"):
            action.add_argument("--profile", type=Path, help="JSON from 'inspect --export'")
        if name == "request":
            action.add_argument("--export", type=Path, required=True, metavar="JSON", help="the new request file")
        action.add_argument("--text", action="store_true", help="print a readable summary instead of JSON")
    actions.add_parser("schema", help="print the JSON Schema of an interpretation")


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
    look = commands.add_parser("inspect", help="describe an AnnData file (.h5ad) and propose the roles of its columns")
    look.add_argument("dataset", type=Path)
    sure = commands.add_parser("confirm", help="turn a study file and a profile into a request for 'plan'")
    sure.add_argument("study", type=Path)
    sure.add_argument("--profile", type=Path, required=True, help="JSON from 'inspect --export'")
    sure.add_argument("--dataset", type=Path, help="the same file, if it has moved since the inspection")
    for command in (look, sure):
        command.add_argument("--text", action="store_true", help="print a readable summary instead of JSON")
        command.add_argument("--export", type=Path, metavar="JSON", help="also write the JSON to a new file")
    _add_study_commands(commands)
    server = commands.add_parser("mcp", help="start the local MCP server for an AI client (standard input and output)")
    server.add_argument(
        "--data-dir",
        type=Path,
        action="append",
        default=[],
        metavar="FOLDER",
        help="a folder with datasets that may be read; can be repeated. Without it, no dataset can be opened",
    )
    server.add_argument("--studies-dir", type=Path, required=True, metavar="FOLDER", help="private study records")
    commands.add_parser("capabilities", help="print the capability registry as JSON")
    args = parser.parse_args(argv)

    if args.command == "capabilities":
        print(json.dumps({name: asdict(c) for name, c in CAPABILITIES.items()}, indent=2))
        return 0
    if args.command in ("inspect", "confirm"):
        return _read_dataset(args)
    if args.command == "mcp":
        return _serve(args)
    if args.command == "study":
        return _study(args)
    try:
        question, dataset = read_request(_read_json(args.request))
        runtime = None
        if getattr(args, "runtime", None):
            runtime = read_runtime(_read_json(args.runtime))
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
