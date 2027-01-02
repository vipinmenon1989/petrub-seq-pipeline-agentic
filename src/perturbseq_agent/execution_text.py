"""A run for its two readers: readable text for the researcher, and a reduced result for an AI client.

The client gets no folders, no names of accounts or partitions, and no labels of donors or samples.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Mapping

from .execution import Executions
from .inspection_text import _printable, sections
from .job_runner import FULL

SAMPLED = "Only a sample of this file is compared. A change outside of it can stay unnoticed."
NO_MODEL = "Written by this program from recorded values. No AI model wrote or approved it."


def _settings(proposal: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The values that were set on purpose, and by whom. All other settings are defaults of the pipeline."""
    found = {}
    for path, origin in proposal["set_explicitly"].items():
        value: Any = proposal["configuration"]
        for name in path.split("."):
            value = value.get(name) if isinstance(value, Mapping) else None
        found[path] = {"value": value, "origin": origin}
    return found


def _lines(values: Mapping[str, Any]) -> List[str]:
    return [f"{name.replace('_', ' ')}: {value}" for name, value in values.items() if value not in (None, "")]


def _environment(environment: Mapping[str, Any]) -> List[str]:
    if environment["kind"] == "apptainer":
        image = environment["image"]
        return [
            f"Apptainer image {image['path']}",
            f"{image['method']}: {image['sha256']}",
            f"program {environment['apptainer']}",
        ]
    return [
        f"Python {environment['python_version']} at {environment['python']}, WITHOUT a container (for development)",
        f"{environment['packages']} packages, sha256 of their versions {environment['packages_sha256']}",
    ]


def proposal_text(shown: Mapping[str, Any]) -> str:
    """Everything a person needs to decide. The complete values are in manifest.json."""
    proposal = shown["proposal"]
    resources, source, agent = proposal["resources"], proposal["input"], proposal["agent"]
    decisions = [f"{n} = {json.dumps(e['value'], ensure_ascii=False)}" for n, e in proposal["decisions"].items()]
    explicit = [f"{n} = {json.dumps(e['value'])}  ({e['origin']})" for n, e in _settings(proposal).items()]
    version = f"{agent['version']}, commit {agent['commit'] or 'unknown'}{', MODIFIED' if agent['modified'] else ''}"
    code = f"code of this program: sha256 {agent.get('code_sha256', 'unknown')}"
    dataset = [source["path"], f"{source['size_bytes']:,} bytes", f"{source['method']}: {source['sha256']}"]
    lines = [f"EXECUTION PROPOSAL {shown['run']}", f"State: {shown['state']}", NO_MODEL]
    lines += sections(
        ("SCIENTIFIC QUESTION", [" ".join(proposal["question"].split())]),
        ("ANALYSES", [f"{a['name']} ({a['evidence']}): {a['purpose']}" for a in proposal["analyses"]]),
        ("CONFIRMED DECISIONS", decisions),
        ("EXPERIMENTAL UNIT", [proposal["experimental_unit"] or "none: no replicate-level inference"]),
        ("LIMITATIONS", proposal["limitations"]),
        ("PLEASE CHECK", proposal["notices"]),
        ("DATASET", dataset + ([SAMPLED] if source["method"] != FULL else [])),
        ("SETTINGS THAT WERE SET ON PURPOSE, all others are defaults of the pipeline", explicit),
        ("OPTIONAL MODULES THAT WOULD RUN", [f"{name} ({origin})" for name, origin in proposal["modules"].items()]),
        ("SOFTWARE", [f"pipeline commit {proposal['pipeline_commit']}", f"this program {version}", code]),
        ("ENVIRONMENT", _environment(proposal["environment"])),
        ("RESOURCES", _lines(resources)),
        ("SCHEDULER", _lines(proposal["scheduler"]) or ["defaults of the cluster"]),
        ("OUTPUT", [f"a new folder in {proposal['output']}"]),
        ("ATTEMPTS", [f"{a['number']}: job {a['job_id'] or 'unknown'}, ended {a['ended']}" for a in shown["attempts"]]),
        ("APPROVAL", _lines(shown["approval"] or {"none": "this attempt is not approved"})),
    )
    lines += ["", "An accepted configuration does not show that the study is scientifically valid."]
    return _printable([*lines, f"Proposal: sha256 {shown['proposal_sha256']}", f"NEXT: {shown['next_step']}"])


def status_text(shown: Mapping[str, Any]) -> str:
    lines = [f"RUN {shown['run']}, study {shown['study']}", f"State: {shown['state']}"]
    attempt, failure = shown["attempt"] or {}, shown["failure"]
    lines += [f"Scheduler: {shown['scheduler_answer']}"] if shown["scheduler_answer"] else []
    facts = {name: attempt.get(name) for name in ("number", "job_id", "submitted", "ended", "message")}
    lines += sections(("ATTEMPT", _lines(facts)), ("RECORDED BY THE SCHEDULER", _lines(attempt.get("scheduler") or {})))
    if failure:
        possible = [failure["what_you_can_do"], f"Logs: {failure['logs']} in the folder of the runs"]
        lines += sections((f"FAILED: {failure['cause']}", [failure["what_failed"]]), ("WHAT YOU CAN DO", possible))
    return _printable([*lines, "", f"NEXT: {shown['next_step']}"])


def results_text(found: Mapping[str, Any]) -> str:
    analyses = [f"{n}: {a['state']}{' - ' + a['note'] if a['note'] else ''}" for n, a in found["analyses"].items()]
    files: Iterable[str] = [f"{file['name']} ({file['size_bytes']:,} bytes)" for file in found["files"]]
    lines = [f"RESULTS OF RUN {found['run']}, attempt {found['attempt']}"]
    lines += sections(
        ("FIVE SEPARATE STATEMENTS, and what was not done", _lines(found["statements"])),
        ("REQUESTED ANALYSES", analyses),
        ("MISSING", found["missing"]),
        ("STAGES OF THE PIPELINE", _lines(found["stages"])),
        ("WARNINGS OF THE PIPELINE", found["pipeline_warnings"]),
        ("PROVENANCE", _lines(found["provenance"])),
        (f"FILES in {found['location']}", files),
    )
    lines += [f"  and {found['files_not_shown']:,} more"] if found["files_not_shown"] else []
    return _printable([*lines, "", found["notice"]])


class AssistantView:
    """The five operations that an AI client can have. Approval, cancellation and reconciliation are not among them."""

    def __init__(self, executions: Executions):
        self._runs = executions
        self._space = executions.workspace

    def _public(self, study: str, value: Any) -> Any:
        return self._space.public(value, self._space.hidden_labels(study))

    def prepare(self, study: str, runtime: Dict[str, Any], resources: Dict[str, Any]) -> Dict[str, Any]:
        return self._proposal(self._runs.prepare(study, runtime, resources))

    def inspect(self, run: str) -> Dict[str, Any]:
        return self._proposal(self._runs.show(run))

    def _proposal(self, shown: Mapping[str, Any]) -> Dict[str, Any]:
        proposal, approval = shown["proposal"], shown["approval"]
        environment = proposal["environment"]
        same = ("study", "question", "analyses", "experimental_unit", "limitations", "notices", "modules", "resources")
        result = {
            **{name: shown[name] for name in ("run", "state", "next_step", "created", "proposal_sha256")},
            **{name: proposal[name] for name in same},
            "decisions": {name: entry["value"] for name, entry in proposal["decisions"].items()},
            "settings": _settings(proposal),
            "input": {name: proposal["input"][name] for name in ("path", "size_bytes", "method", "sha256")},
            "output": proposal["output"],
            "pipeline_commit": proposal["pipeline_commit"],
            "environment": {
                "kind": environment["kind"],
                "sha256": environment.get("image", {}).get("sha256") or environment.get("packages_sha256"),
            },
            "approved": bool(approval),
            "attempts": shown["attempts"],
        }
        return self._public(proposal["study"], result)

    def submit(self, run: str) -> Dict[str, Any]:
        return self._status(self._runs.submit(run))

    def status(self, run: str) -> Dict[str, Any]:
        return self._status(self._runs.status(run))

    def _status(self, shown: Dict[str, Any]) -> Dict[str, Any]:
        attempt = dict(shown["attempt"] or {})
        if attempt.pop("message", ""):  # messages of the scheduler can name accounts and partitions
            attempt["scheduler_message"] = "The researcher sees it with 'run status' in a terminal."
        scheduler = attempt.get("scheduler") or {}
        if "reason" in scheduler:  # "ReqNodeNotAvail, UnavailableNodes:..." names computers. The code is enough
            code = re.match(r"\w+(?=,|$)", scheduler["reason"])
            attempt["scheduler"] = {**scheduler, "reason": code[0] if code else "see 'run status' in a terminal"}
        return self._public(shown["study"], {**shown, "attempt": attempt or None})

    def results(self, run: str) -> Dict[str, Any]:
        found = self._runs.results(run)
        # Warnings and error texts of the pipeline are free text about the data. The researcher reads them.
        warnings = len(found.pop("pipeline_warnings"))
        for analysis in found["analyses"].values():
            if analysis["state"] == "failed" and analysis["note"]:
                analysis["note"] = "The researcher sees the error text with 'run results' in a terminal."
        return self._public(found["study"], {**found, "number_of_pipeline_warnings": warnings})
