"""From an accepted configuration to a recorded run: proposal, approval, submission, state and results.

A run is a folder with files that a person can read:

    RUN/manifest.json         what was proposed. Written once
    RUN/state.json            approval, attempts, present state and history
    RUN/attempts/1/job/       script, configuration and pipeline source of this attempt
    RUN/attempts/1/log/       what the job wrote: start, end, output of SLURM

An approval belongs to the checksum of one proposal and to one attempt. Before a submission, the proposal is built
again from the files of this moment; any difference stops it. Nothing here retries, repairs or deletes a run.
"""

from __future__ import annotations

import errno
import fcntl
import functools
import getpass
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from . import __version__, job_runner
from .capabilities import CAPABILITIES
from .job_runner import file_identity
from .launch import JobFolder, Settings, environment_identity, job_description, job_script, plain_path, read_resources
from .pipeline_adapter import write_configuration
from .schemas import SchemaError
from .slurm import JobReport, SchedulerUnavailable, Slurm, SubmissionRefused, SubmissionUncertain
from .workspace import Workspace, WorkspaceError, approved_folder, save_private

#: State -> states that can follow. SUBMITTING means: written down before sbatch is called.
TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    "AWAITING_APPROVAL": ("APPROVED",),
    "APPROVED": ("SUBMITTING", "AWAITING_APPROVAL"),
    "SUBMITTING": ("SUBMITTED", "FAILED", "UNKNOWN"),
    "SUBMITTED": ("PENDING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "UNKNOWN"),
    "PENDING": ("RUNNING", "COMPLETED", "FAILED", "CANCELLED", "UNKNOWN"),
    "RUNNING": ("PENDING", "COMPLETED", "FAILED", "CANCELLED", "UNKNOWN"),
    "UNKNOWN": ("SUBMITTED", "PENDING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED"),
    "COMPLETED": (),
    "FAILED": ("APPROVED",),
    "CANCELLED": ("APPROVED",),
}
ACTIVE = ("SUBMITTING", "SUBMITTED", "PENDING", "RUNNING", "UNKNOWN")
ENDED = ("COMPLETED", "FAILED", "CANCELLED")
MAX_FILES = 200
#: The pipeline commit that this version was tested with. A test compares it with CI, guides and examples.
TESTED_PIPELINE = "f276c2ad6b6132391b72dc208b053c4e28820a7f"

EXECUTION_CODES = {
    "RUN_NOT_FOUND": "There is no run with this identifier",
    "CONFIGURATION_NOT_READY": "The pipeline did not accept the configuration, or something is missing",
    "PIPELINE_MISMATCH": "The configuration was checked with another pipeline version than the one that would run",
    "INPUT_NOT_SUPPORTED": "Only one .h5ad file can be the input of a run",
    "OUTPUT_NOT_ALLOWED": "The output folder is not inside an approved one, or is not empty",
    "CONTAINER_NOT_USABLE": "The selected image is missing or cannot be read. Nothing else is used instead",
    "ALREADY_PREPARED": "The same execution is approved or active under another identifier",
    "NOT_APPROVED": "The researcher has not approved this attempt",
    "APPROVAL_NOT_VALID": "The approval cannot be given or used in this state, or the typed words are not right",
    "CHANGED_AFTER_PROPOSAL": "Something is not as it was proposed. A new proposal is needed",
    "ALREADY_SUBMITTED": "This attempt has a job already",
    "SUBMISSION_UNCERTAIN": "A job may exist. This has to be clarified before another submission",
    "SCHEDULER_UNAVAILABLE": "The scheduler gave no answer, so the step may not have happened. Ask for the state",
    "NOT_FINISHED": "The run has not ended, so there are no results to list",
    "NO_ACTIVE_JOB": "The run has no active job that could be cancelled",
}

#: Cause -> what failed, and what the researcher can do. The program does none of it.
FAILURES = {
    "OUT_OF_MEMORY": (
        "The job used more memory than requested and was stopped by the system.",
        "Compare the peak memory with the request. Prepare a new proposal with more memory, or ask whether all modules "
        "are needed. Do not remove cells only to save memory.",
    ),
    "TIMEOUT": (
        "The time limit was reached and the job was stopped.",
        "Look at the last completed stage. Prepare a new proposal with more time. It starts from the beginning.",
    ),
    "NODE_FAILURE": ("The computer that ran the job failed.", "Approve another attempt, or ask the administrators."),
    "PREEMPTED": ("The cluster stopped the job for another one.", "Approve another attempt."),
    "INPUT_MISSING": (
        "The dataset was not there when the job started.",
        "Restore the file, or prepare a new proposal.",
    ),
    "INPUT_CHANGED": (
        "The dataset was not the approved one when the job started. The pipeline was not started.",
        "Find out who changed the file. Inspect it, and prepare a new proposal.",
    ),
    "CONFIGURATION_CHANGED": ("The configuration was not the approved one.", "Prepare a new proposal."),
    "CONTAINER_MISSING": (
        "The image could not be read on the compute node.",
        "Check its place. Nothing else was used.",
    ),
    "CONTAINER_CHANGED": ("The image was not the approved one.", "Prepare a new proposal with the present image."),
    "APPTAINER_MISSING": ("Apptainer was not found on the compute node.", "Correct its path in the settings."),
    "CONTAINER_START_FAILED": (
        "Apptainer could not start the image.",
        "Read slurm.err. Typical causes are folders that cannot be mounted and missing rights on the node.",
    ),
    "PERMISSION_DENIED": ("A file or folder could not be used by the job.", "Check the rights of input and output."),
    "ALREADY_STARTED": ("This attempt was started before, or was given up.", "Look at the other job first."),
    "SUBMISSION_REFUSED": (
        "The scheduler did not accept the request. There is no job.",
        "Read the message. Often the partition, the account or a resource is not available.",
    ),
    "NOT_SUBMITTED": ("The researcher stated that no job exists for this attempt.", "Approve another attempt."),
    "PIPELINE_FAILED": (
        "The scientific pipeline reported an error.",
        "Read the log of the pipeline and the state of its stages. Do not change science only to get a result.",
    ),
    "UNEXPECTED_EXIT": ("The job ended with a code that this program does not know.", "Read slurm.err and slurm.out."),
}


class ExecutionError(WorkspaceError):
    """An execution step was refused. ``code`` is one of EXECUTION_CODES."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def checksum(proposal: Mapping[str, Any]) -> str:
    """The identity of a proposal: every value in it counts."""
    text = json.dumps(proposal, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def differences(old: Any, new: Any, path: str = "") -> List[str]:
    """Names of the values that differ. The values themselves are not repeated, they can be long or private."""
    if isinstance(old, Mapping) and isinstance(new, Mapping):
        names = sorted({*old, *new})
        return [found for n in names for found in differences(old.get(n), new.get(n), f"{path}.{n}" if path else n)]
    return [] if old == new else [path]


def _git(folder: Path, *arguments: str) -> bytes:
    # A repository of another person could otherwise start programs through its own settings.
    command = ["git", "-c", "core.fsmonitor=false", "-C", str(folder), *arguments]
    try:
        return subprocess.run(command, capture_output=True, check=True, timeout=60).stdout
    except subprocess.SubprocessError as error:
        raise OSError(errno.EIO, "Git gave no usable answer for the repository") from error


@functools.lru_cache(maxsize=None)
def _agent_identity() -> Dict[str, Any]:
    """This program writes the job script, so its exact code belongs to the approval. The code is loaded once."""
    package = Path(__file__).resolve().parent
    folder = package.parents[1]
    files = {path.relative_to(package).as_posix(): path.read_bytes() for path in package.rglob("*.py")}
    code = checksum({name: hashlib.sha256(content).hexdigest() for name, content in files.items()})
    try:
        if Path(_git(folder, "rev-parse", "--show-toplevel").decode().strip()).resolve() != folder:
            raise OSError("installed inside another repository")
        commit = _git(folder, "rev-parse", "HEAD").decode().strip()
        modified = bool(_git(folder, "status", "--porcelain", "--", "src").strip())
    except OSError:
        commit, modified = None, None  # an installed package
    return {"version": __version__, "commit": commit, "modified": modified, "code_sha256": code}


class Executions:
    """All runs of one settings file."""

    def __init__(self, settings: Settings, scheduler: Optional[Slurm] = None):
        self.settings = settings
        self.scheduler = scheduler or Slurm(settings.slurm_commands)
        self.workspace = Workspace(settings.data_dirs, settings.studies_dir)
        self.runs = approved_folder(settings.runs_dir, create=True)
        self.outputs = tuple(approved_folder(folder, create=True) for folder in settings.output_dirs)
        folders = [*self.workspace.data, self.workspace.studies, self.runs, *self.outputs]
        for number, one in enumerate(folders):
            if any(one == other or one in other.parents or other in one.parents for other in folders[number + 1 :]):
                raise WorkspaceError("PATH_NOT_ALLOWED", "data, studies, runs and outputs need separate folders")
        self.workspace.hidden += [self.runs, *self.outputs, settings.pipeline_dir]
        environment = settings.environment
        used = (environment.image, environment.apptainer, Path(environment.python))
        self.workspace.hidden += [path.parent for path in used if path and path.is_absolute()]

    # --- Files of a run ---------------------------------------------------------------------

    def _folder(self, run: str) -> Path:
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{6}", run) or not (self.runs / run / "manifest.json").is_file():
            raise ExecutionError("RUN_NOT_FOUND", f"there is no run {run!r}")
        return self.runs / run

    @contextmanager
    def _locked(self, run: str) -> Iterator[Path]:
        """One change of a run at a time, also between programs."""
        folder = self._folder(run)
        with open(folder / ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield folder

    @staticmethod
    def _read(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _move(self, folder: Path, state: Dict[str, Any], target: str, reason: str) -> None:
        """Change the state and write it down at once. The same state again is no change."""
        source = state["state"]
        if target != source:
            if target not in TRANSITIONS[source]:
                raise ValueError(f"transition {source} -> {target} is not allowed")
            state["history"].append({"from": source, "to": target, "time": _now(), "reason": reason})
            state["state"] = target
        save_private(state, folder / "state.json")

    def list_runs(self) -> List[Dict[str, Any]]:
        """Identifier, study and stored state of every run, newest first."""
        found = []
        for path in sorted(self.runs.glob("*/state.json"), reverse=True):
            study = self._read(path.parent / "manifest.json")["proposal"]["study"]
            found.append({"run": path.parent.name, "study": study, "state": self._read(path)["state"]})
        return found

    # --- Proposal -----------------------------------------------------------------------------

    def _proposal(self, request: Mapping[str, Any]) -> Dict[str, Any]:
        """Everything that determines the run, read from the files of this moment."""
        study, runtime = request["study"], request["runtime"]
        resources = read_resources(request["resources"], self.settings.limits)
        record, workflow, shown, resolved = self.workspace.resolved_configuration(study, runtime)
        if resolved is None or workflow.plan is None:
            details = {
                "missing": shown.missing,
                "conflicts": shown.conflicts,
                "pipeline_message": shown.pipeline_message,
            }
            raise ExecutionError("CONFIGURATION_NOT_READY", "only an accepted configuration can be proposed", **details)
        resolved = json.loads(json.dumps(resolved))
        self._check_pipeline(Path(shown.pipeline_source or "/"))
        if not resolved["input"].get("h5ad") or resolved["input"].get("mtx_dirs"):
            raise ExecutionError("INPUT_NOT_SUPPORTED", "the run needs 'input.h5ad' as its only input")
        source = plain_path(resolved["input"]["h5ad"], "input.h5ad")
        output = self._output(resolved["run"]["outdir"])
        resolved["run"]["outdir"] = str(output)
        try:
            environment = environment_identity(self.settings.environment)
        except OSError as error:
            message = f"the environment of the settings cannot be used: {error.strerror}"
            raise ExecutionError("CONTAINER_NOT_USABLE", message) from error
        jobs = resolved.get("compute", {}).get("n_jobs")
        notices = list(shown.notices)
        if isinstance(jobs, int) and jobs > resources.cpus:
            notices.append(f"compute.n_jobs = {jobs} is more than the {resources.cpus} requested CPUs.")
        if self.settings.pipeline_commit != TESTED_PIPELINE:
            notices.append(
                "The pipeline commit of the settings is not the one that this program was tested with "
                f"({TESTED_PIPELINE[:12]}). Older commits can use lanes instead of the confirmed experimental unit."
            )
        plan = workflow.plan
        return {
            "study": study,
            "question": record.question,
            "decisions": {name: {"value": e["value"], "confirmed": e["via"]} for name, e in record.decisions.items()},
            "analyses": [
                {"name": s.capability, "purpose": s.purpose, "evidence": s.evidence_level} for s in plan.steps
            ],
            "experimental_unit": plan.experimental_unit,
            "limitations": list(shown.limitations),
            "notices": notices,
            "modules": shown.modules,
            "stages_always_run": list(shown.stages_always_run),
            "configuration": resolved,
            "set_explicitly": shown.origin,
            "input": file_identity(source),
            "pipeline_commit": self.settings.pipeline_commit,
            "agent": _agent_identity(),
            "environment": environment,
            "resources": asdict(resources),
            "scheduler": {name: getattr(self.settings, name) for name in ("partition", "account", "qos")},
            "output": str(output),
        }

    def _check_pipeline(self, package: Path) -> None:
        """The version that accepted the configuration must be the version that will run."""
        commit = self.settings.pipeline_commit
        try:
            same = package.resolve() == (self.settings.pipeline_dir / "src/perturbseq_pipeline").resolve()
            lines = (
                _git(package, "status", "--porcelain=v2", "--branch", "--", ".").decode().splitlines() if same else []
            )
            same = f"# branch.oid {commit}" in lines and all(line.startswith("#") for line in lines)
        except OSError as error:
            raise ExecutionError("PIPELINE_MISMATCH", "the pipeline folder is not a usable Git repository") from error
        if not same:
            message = (
                "the configuration was not checked with the unchanged, selected commit. Check PYTHONPATH and the clone"
            )
            raise ExecutionError("PIPELINE_MISMATCH", message)

    def _output(self, name: str) -> Path:
        """An output folder inside an approved one. Relative names belong to the first approved folder."""
        path = Path(os.path.realpath(self.outputs[0] / name)) if self.outputs else None
        if path is None or not any(folder in path.parents for folder in self.outputs):
            message = f"{name!r} is not inside an approved output folder"
            raise ExecutionError("OUTPUT_NOT_ALLOWED", message)
        return plain_path(path, "run.outdir")

    @staticmethod
    def _check_empty(output: Path, run: str = "") -> None:
        """Nothing may be there, except a folder that an interrupted submission of this run has left."""
        if output.exists() and (not output.is_dir() or any(not run or run not in p.name for p in output.iterdir())):
            raise ExecutionError(
                "OUTPUT_NOT_ALLOWED", "the output folder is not empty. Existing results are never mixed"
            )

    def prepare(self, study: str, runtime: Optional[Mapping[str, Any]], resources: Mapping[str, Any]) -> Dict[str, Any]:
        """Write a proposal. It starts nothing and approves nothing."""
        request = {"study": study, "runtime": dict(runtime or {}), "resources": dict(resources)}
        proposal = self._proposal(request)
        self._check_empty(Path(proposal["output"]))
        for known in self.list_runs():
            if (
                known["state"] in ENDED
                or self._read(self.runs / known["run"] / "manifest.json")["proposal"] != proposal
            ):
                continue
            if known["state"] == "AWAITING_APPROVAL":
                return self.show(known["run"])
            raise ExecutionError("ALREADY_PREPARED", f"run {known['run']} is the same execution", run=known["run"])
        run = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        folder = self.runs / run
        folder.mkdir(mode=0o700)
        manifest = {"manifest_version": 1, "run": run, "created": _now(), "proposal_sha256": checksum(proposal)}
        save_private(
            {"state": "AWAITING_APPROVAL", "approval": None, "attempts": [], "history": []}, folder / "state.json"
        )
        save_private({**manifest, "request": request, "proposal": proposal}, folder / "manifest.json")
        return self.show(run)

    def _load(self, folder: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        manifest, state = self._read(folder / "manifest.json"), self._read(folder / "state.json")
        if checksum(manifest["proposal"]) != manifest["proposal_sha256"]:
            raise ExecutionError("CHANGED_AFTER_PROPOSAL", "the manifest was edited. Prepare a new proposal")
        return manifest, state

    def show(self, run: str) -> Dict[str, Any]:
        """Proposal, approval and stored state. Does not ask the scheduler."""
        manifest, state = self._load(self._folder(run))
        return {
            **{key: manifest[key] for key in ("run", "created", "proposal_sha256", "proposal")},
            "approval": state["approval"],
            "state": state["state"],
            "attempts": [{k: a[k] for k in ("number", "job_id", "submitted", "ended")} for a in state["attempts"]],
            "next_step": self._next_step(run, state["state"]),
        }

    @staticmethod
    def _next_step(run: str, state: str) -> str:
        approve = f"The researcher reads the proposal and approves it in a terminal: run approve {run}"
        return {
            "AWAITING_APPROVAL": approve,
            "APPROVED": "The approved attempt can be submitted once.",
            "COMPLETED": "List the results. A completed job does not show that every analysis succeeded.",
            "FAILED": "Explain the cause. Changed settings need a new proposal. Nothing is repeated automatically. "
            f"To repeat the same execution: run approve {run}",
            "CANCELLED": f"To repeat the same execution, the researcher approves another attempt: run approve {run}",
            "UNKNOWN": f"Ask for the state again. If it stays unknown, the researcher decides: run reconcile {run}",
        }.get(state, "Ask for the state again later.")

    def _changes(self, manifest: Mapping[str, Any]) -> List[str]:
        return differences(manifest["proposal"], self._proposal(manifest["request"]))

    def _refuse_changes(self, manifest: Mapping[str, Any]) -> None:
        changed = self._changes(manifest)
        if changed:
            message = "the execution is not the proposed one any more. Prepare a new proposal"
            raise ExecutionError("CHANGED_AFTER_PROPOSAL", message, changed=changed)

    # --- Approval ------------------------------------------------------------------------------

    @staticmethod
    def phrase(action: str, manifest: Mapping[str, Any]) -> str:
        """The words to type. They contain a part of the checksum, so they fit only to this proposal."""
        return f"{action} {manifest['proposal_sha256'][:8]}"

    def approvable(self, run: str) -> Dict[str, Any]:
        """The proposal, if an approval would be possible now. Used before the person is asked."""
        manifest, state = self._load(self._folder(run))
        if "APPROVED" not in TRANSITIONS[state["state"]]:
            raise ExecutionError("APPROVAL_NOT_VALID", f"a run in the state {state['state']} cannot be approved")
        self._refuse_changes(manifest)
        if not state["attempts"]:
            self._check_empty(Path(manifest["proposal"]["output"]), run)
        return self.show(run)

    def approve(self, run: str, words: str, via: str) -> Dict[str, Any]:
        """Record the approval of one attempt. Called by the terminal, never offered as a tool.

        ``submit`` builds the proposal again, so an approval of something that has changed meanwhile has no effect.
        """
        with self._locked(run) as folder:
            manifest, state = self._load(folder)
            if "APPROVED" not in TRANSITIONS[state["state"]] or words != self.phrase("approve", manifest):
                raise ExecutionError("APPROVAL_NOT_VALID", "nothing was approved")
            state["approval"] = {
                "proposal_sha256": manifest["proposal_sha256"],
                "attempt": len(state["attempts"]) + 1,
                "approved": _now(),
                "account": getpass.getuser(),
                "via": via,
            }
            self._move(folder, state, "APPROVED", f"approved through: {via}")
        return self.show(run)

    # --- Submission -----------------------------------------------------------------------------

    def submit(self, run: str) -> Dict[str, Any]:
        """Submit the approved attempt once."""
        with self._locked(run) as folder:
            manifest, state = self._load(folder)
            self._check_submittable(manifest, state)
            try:
                self._refuse_changes(manifest)
            except ExecutionError as error:
                if error.code == "CHANGED_AFTER_PROPOSAL":
                    state["approval"] = None
                    self._move(folder, state, "AWAITING_APPROVAL", "the approval ended, because something changed")
                raise
            proposal, number = manifest["proposal"], len(state["attempts"]) + 1
            if number == 1:
                self._check_empty(Path(proposal["output"]), run)
            job, name = self._place(folder, number), f"psa-{run}-{number}"
            output = self._attempt_output(proposal, run, number)
            self._write_job(proposal, job, output, name)
            attempt = {"number": number, "approval": state["approval"], "job_name": name, "job_id": None}
            attempt.update(output=str(output), submitted=_now(), ended=None, scheduler=None, failure=None, message="")
            state["attempts"].append(attempt)
            state["approval"] = None  # used
            # From here on, a job may exist. This is written down before the scheduler is asked.
            self._move(folder, state, "SUBMITTING", f"attempt {number}")
            try:
                attempt["job_id"] = self.scheduler.submit(job.script)
                self._move(folder, state, "SUBMITTED", f"job {attempt['job_id']}")
            except SubmissionRefused as error:
                attempt.update(failure="SUBMISSION_REFUSED", message=str(error), ended=_now())
                self._move(folder, state, "FAILED", "the scheduler refused the job")
            except SubmissionUncertain as error:
                attempt["message"] = str(error)
                self._move(folder, state, "UNKNOWN", "it is not known whether the job was accepted")
            return self._status(run, manifest, state)

    def _check_submittable(self, manifest: Mapping[str, Any], state: Mapping[str, Any]) -> None:
        if state["state"] in ("SUBMITTING", "UNKNOWN") and not state["attempts"][-1]["job_id"]:
            raise ExecutionError(
                "SUBMISSION_UNCERTAIN", "an earlier submission may have created a job. Ask for the state"
            )
        if state["state"] in (*ACTIVE, "COMPLETED"):
            number = state["attempts"][-1]["job_id"]
            raise ExecutionError("ALREADY_SUBMITTED", f"this run has job {number} already", job_id=number)
        approval = state["approval"]
        if state["state"] != "APPROVED" or not approval:
            raise ExecutionError("NOT_APPROVED", self._next_step(manifest["run"], "AWAITING_APPROVAL"))
        if (approval["proposal_sha256"], approval["attempt"]) != (
            manifest["proposal_sha256"],
            len(state["attempts"]) + 1,
        ):
            raise ExecutionError("NOT_APPROVED", "the approval belongs to another proposal or attempt")

    @staticmethod
    def _place(folder: Path, number: int) -> JobFolder:
        return JobFolder(folder / "attempts" / str(number))

    @staticmethod
    def _attempt_output(proposal: Mapping[str, Any], run: str, number: int) -> Path:
        """Each attempt has its own folder, so results of an earlier one stay as they are."""
        return Path(proposal["output"]) / f"{run}-{number}"

    def _write_job(self, proposal: Mapping[str, Any], job: JobFolder, output: Path, name: str) -> None:
        """All files of an attempt. Until they are complete, the scheduler is not asked, so no job can exist."""
        plain_path(job.root, "folders.runs")
        if output.exists() and any(output.iterdir()):
            raise ExecutionError("OUTPUT_NOT_ALLOWED", "the output folder of this attempt is not empty")
        job.root.parent.mkdir(mode=0o700, exist_ok=True)
        if job.root.exists():  # an earlier call was interrupted here. Its files are kept beside the new ones
            job.root.rename(job.root.with_name(f"{job.root.name}-interrupted-{secrets.token_hex(3)}"))
        for folder in (job.root, job.job, job.log, job.temporary, job.source):
            folder.mkdir(mode=0o700)
        write_configuration(proposal["configuration"], job.config)
        shutil.copyfile(job_runner.__file__, job.runner)
        write_source(self.settings.pipeline_dir, proposal["pipeline_commit"], job.source)
        output.mkdir(parents=True, exist_ok=True)
        save_private(job_description(proposal, job, output), job.description)
        job.script.write_text(job_script(proposal, job, output, name), encoding="utf-8")

    def dry_run(self, run: str) -> Dict[str, Any]:
        """The script that a submission would use. Writes nothing and contacts nobody."""
        folder = self._folder(run)
        manifest, state = self._load(folder)
        proposal, number = manifest["proposal"], len(state["attempts"]) + 1
        job, output = self._place(folder, number), self._attempt_output(proposal, run, number)
        script = job_script(proposal, job, output, f"psa-{run}-{number}")
        command = f"sbatch --parsable {job.script}"
        return {"dry_run": True, "run": run, "state": state["state"], "command": command, "script": script}

    # --- State ----------------------------------------------------------------------------------

    def status(self, run: str) -> Dict[str, Any]:
        """Ask the scheduler, if a job can still change, and store what it says."""
        with self._locked(run) as folder:
            manifest, state = self._load(folder)
            answer = ""
            if state["state"] in ACTIVE:
                try:
                    answer = self._update(folder, state)
                except SchedulerUnavailable as error:
                    answer = f"UNAVAILABLE: {error}. The state below is the last known one."
            return self._status(run, manifest, state, answer)

    def _update(self, folder: Path, state: Dict[str, Any]) -> str:
        attempt = state["attempts"][-1]
        if attempt["job_id"] is None:  # the answer to sbatch was lost
            self._move(folder, state, "UNKNOWN", "a submission has no recorded job number")
            found = self.scheduler.find(attempt["job_name"])
            if len(found) != 1:
                return f"The scheduler knows {len(found)} jobs with the name of this attempt."
            attempt["job_id"] = found[0].job_id
            self._move(folder, state, "SUBMITTED", f"job {found[0].job_id} was found by its name")
        report = self.scheduler.query(attempt["job_id"])
        if report is None:
            self._move(folder, state, "UNKNOWN", "the scheduler has no record of the job")
            return "NO RECORD: the accounting can be late. This is not a completion. Ask again."
        if report.name != attempt["job_name"]:
            self._move(folder, state, "UNKNOWN", "the job number belongs to another job")
            return "WRONG JOB: this number belongs to a job with another name."
        attempt["scheduler"] = {key: value for key, value in asdict(report).items() if value}
        target = report.run_state
        if target in ENDED:
            if report.source != "sacct" and target != "CANCELLED":
                # Without the accounting, exit code and memory are missing. They come a little later.
                self._move(folder, state, state["state"], "")
                return f"The job has ended ({report.state}). The accounting record is still missing. Ask again."
            attempt["ended"] = report.finished or _now()
        if target == "FAILED" or (target == "COMPLETED" and report.exit_code not in ("", "0:0")):
            target, attempt["failure"] = "FAILED", self._cause(report, self._finish(folder, attempt))
        self._move(folder, state, target, f"{report.source}: {report.state}")
        return f"{report.state} ({report.source})"

    def _finish(self, folder: Path, attempt: Mapping[str, Any]) -> Dict[str, Any]:
        """What the job wrote at its end. Missing if it was stopped from outside."""
        path = JobFolder(folder / "attempts" / str(attempt["number"])).log / "finished.json"
        try:
            return self._read(path)
        except (OSError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _cause(report: JobReport, end: Mapping[str, Any]) -> str:
        known = {
            "OUT_OF_MEMORY": "OUT_OF_MEMORY",
            "TIMEOUT": "TIMEOUT",
            "DEADLINE": "TIMEOUT",
            "PREEMPTED": "PREEMPTED",
        }
        known.update(NODE_FAIL="NODE_FAILURE", BOOT_FAIL="NODE_FAILURE")
        if report.state in known:
            return known[report.state]
        code = report.exit_code.partition(":")[0]
        number = int(code) if code.isdigit() else -1
        if number in job_runner.EXIT_CODES:
            return job_runner.EXIT_CODES[number]
        if end.get("pipeline_started") and number in (1, 2):
            return "PIPELINE_FAILED"
        return "CONTAINER_START_FAILED" if number == 255 and not end else "UNEXPECTED_EXIT"

    def _status(self, run: str, manifest: Any, state: Mapping[str, Any], answer: str = "") -> Dict[str, Any]:
        attempt = state["attempts"][-1] if state["attempts"] else None
        shown: Dict[str, Any] = {"run": run, "study": manifest["proposal"]["study"], "state": state["state"]}
        shown["scheduler_answer"] = answer or None
        shown["attempt"] = None
        shown["failure"] = None
        if attempt:
            keys = ("number", "job_id", "submitted", "ended", "scheduler", "message")
            shown["attempt"] = {key: attempt[key] for key in keys}
            if attempt["failure"]:
                what, possible = FAILURES[attempt["failure"]]
                shown["failure"] = {"cause": attempt["failure"], "what_failed": what, "what_you_can_do": possible}
                shown["failure"]["logs"] = f"{run}/attempts/{attempt['number']}/log"
        shown["next_step"] = self._next_step(run, state["state"])
        return shown

    # --- Decisions of the researcher about a job ---------------------------------------------------

    def cancel(self, run: str, words: str) -> Dict[str, Any]:
        """Cancel the job of this run. Other jobs cannot be named. Called by the terminal only."""
        with self._locked(run) as folder:
            manifest, state = self._load(folder)
            attempt = state["attempts"][-1] if state["attempts"] else {"job_id": None}
            if state["state"] not in ACTIVE or not attempt["job_id"]:
                raise ExecutionError("NO_ACTIVE_JOB", f"the state is {state['state']}")
            if words != self.phrase("cancel", manifest):
                raise ExecutionError("APPROVAL_NOT_VALID", "nothing was cancelled")
            try:
                self.scheduler.cancel(attempt["job_id"], attempt["job_name"])
            except ValueError as error:
                raise ExecutionError("NO_ACTIVE_JOB", str(error)) from error
            except SchedulerUnavailable as error:
                raise ExecutionError("SCHEDULER_UNAVAILABLE", f"{error}. The job may still run") from error
        return self.status(run)

    def give_up(self, run: str, words: str) -> Dict[str, Any]:
        """Close an attempt whose submission was lost, after the scheduler was asked and knows no such job."""
        current = self.status(run)
        with self._locked(run) as folder:
            manifest, state = self._load(folder)
            attempt = state["attempts"][-1] if state["attempts"] else None
            if state["state"] != "UNKNOWN" or not attempt or attempt["job_id"]:
                raise ExecutionError(
                    "APPROVAL_NOT_VALID", f"there is no lost submission; the state is {state['state']}"
                )
            if not (current["scheduler_answer"] or "").startswith("The scheduler knows 0 jobs"):
                raise ExecutionError(
                    "SUBMISSION_UNCERTAIN", "the scheduler must first answer that it knows no such job"
                )
            if words != self.phrase("no job", manifest):
                raise ExecutionError("APPROVAL_NOT_VALID", "nothing was changed")
            try:  # if the job appears after all, it finds this file and ends at once
                with open(self._place(folder, attempt["number"]).log / "started.json", "x") as file:
                    json.dump({"given_up": _now()}, file)
            except FileExistsError as error:
                raise ExecutionError("SUBMISSION_UNCERTAIN", "the job has started, so it exists") from error
            attempt.update(failure="NOT_SUBMITTED", ended=_now())
            self._move(folder, state, "FAILED", "the researcher stated that there is no job")
            return self._status(run, manifest, state)

    # --- Results ------------------------------------------------------------------------------------

    def results(self, run: str) -> Dict[str, Any]:
        """What the last attempt left behind: names, sizes and records of the pipeline, no scientific values."""
        folder = self._folder(run)
        manifest, state = self._load(folder)
        if state["state"] not in ENDED or not state["attempts"]:
            raise ExecutionError("NOT_FINISHED", f"the state is {state['state']}")
        attempt, proposal = state["attempts"][-1], manifest["proposal"]
        output, end = Path(attempt["output"]), self._finish(folder, attempt)
        stages = {row["module"]: row for row in self._record(output / "logs/module_status.json", [])}
        record = self._record(output / "logs/run_manifest.json", {})
        analyses = {}
        for analysis in proposal["analyses"]:
            row = stages.get(CAPABILITIES[analysis["name"]].config_section)
            analyses[analysis["name"]] = {
                "state": row["status"] if row else "not reached",
                "note": row["note"] if row else "",
            }
        wanted = ("basic_qc",) if proposal["configuration"]["run"].get("stop_after") == "qc" else ("outputs", "report")
        missing = [] if record else ["logs/run_manifest.json"]
        missing += [f"stage '{name}'" for name in wanted if stages.get(name, {}).get("status") != "completed"]
        missing += [f"analysis '{n}' ({a['state']})" for n, a in analyses.items() if a["state"] != "completed"]
        for name, path in (record.get("outputs") or {}).items():
            if path and not (output / str(path)).exists():
                missing.append(f"{name}: {Path(str(path)).name}")
        paths = sorted(path for path in output.rglob("*") if path.is_file()) if output.is_dir() else []
        files = [{"name": str(path.relative_to(output)), "size_bytes": path.stat().st_size} for path in paths]
        finished = end.get("exit_code") == 0 and not any(item.startswith(("logs/", "stage")) for item in missing)
        process = f"exit code {end['exit_code']}" if end else "no record of a normal end"
        scheduler = attempt["scheduler"] or {}
        inventory = {
            "run": run,
            "study": proposal["study"],
            "attempt": attempt["number"],
            "statements": {
                "job": state["state"],
                "process": process,
                "pipeline": "FINISHED" if finished else "NOT FINISHED",
                "requested_analyses": "ALL COMPLETED"
                if all(a["state"] == "completed" for a in analyses.values())
                else "NOT ALL COMPLETED",
                "outputs": "INCOMPLETE" if missing else "COMPLETE",
                "scientific_findings": "NOT INTERPRETED",
            },
            "analyses": analyses,
            "missing": missing,
            "stages": {name: row["status"] for name, row in stages.items()},
            "pipeline_warnings": [str(text) for text in record.get("warnings") or []][:50],
            "provenance": {
                "job_id": attempt["job_id"],
                "submitted": attempt["submitted"],
                **{key: scheduler.get(key) for key in ("started", "finished", "exit_code", "elapsed_seconds")},
                **{key: scheduler.get(key) for key in ("cpu_time", "peak_memory", "cpus", "requested_memory")},
                "proposal_sha256": manifest["proposal_sha256"],
                "configuration_sha256": self._configuration(folder, attempt["number"]),
                "input_sha256": proposal["input"]["sha256"],
                "input_method": proposal["input"]["method"],
                "input_unchanged_at_the_end": end.get("input_unchanged"),
                "pipeline_commit": proposal["pipeline_commit"],
                "environment": {
                    "kind": proposal["environment"]["kind"],
                    "sha256": proposal["environment"].get("image", {}).get("sha256")
                    or proposal["environment"].get("packages_sha256"),
                },
            },
            "location": str(output),
            "files": files,
            "notice": "A skipped, failed or missing analysis is not evidence of no effect. Nothing is interpreted.",
        }
        save_private(inventory, folder / "attempts" / str(attempt["number"]) / "results.json")
        # There can be a figure for every gene, so figures are the first to be left out of the answer.
        shown = sorted(files, key=lambda file: file["name"].startswith("figures/"))[:MAX_FILES]
        return {**inventory, "files": shown, "files_not_shown": len(files) - len(shown)}

    def _record(self, path: Path, empty: Any) -> Any:
        """A record of the pipeline. A job that was stopped can leave half a file."""
        try:
            content = self._read(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return empty
        return content if isinstance(content, type(empty)) else empty

    def _configuration(self, folder: Path, number: int) -> Optional[str]:
        description = self._record(JobFolder(folder / "attempts" / str(number)).description, {})
        return description.get("configuration", {}).get("sha256")


def write_source(repository: Path, commit: str, target: Path) -> None:
    """Write the source of one commit of the pipeline into an empty folder. The clone is not changed."""
    with tarfile.open(fileobj=io.BytesIO(_git(repository, "archive", commit, "src"))) as files:
        for member in files.getmembers():
            plain = member.isfile() or member.isdir()
            if not plain or ".." in Path(member.name).parts or member.name.startswith("/"):
                raise SchemaError("the pipeline source contains links or unusual paths")
        options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        files.extractall(target, **options)
