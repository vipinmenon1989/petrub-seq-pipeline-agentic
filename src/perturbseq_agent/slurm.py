"""The only place that talks to SLURM. Four commands, fixed arguments, no shell.

Each answer is checked. If an answer is missing, the functions say so: an unknown state is never reported as success.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

JOB_NAME = re.compile(r"psa-\d{8}-\d{6}-[0-9a-f]{6}-\d{1,3}")
JOB_ID = re.compile(r"\d{1,18}")
TIMEOUT = 60  # seconds for one answer

#: State of SLURM -> state of a run. Anything else is UNKNOWN.
STATES = {
    **dict.fromkeys(("PENDING", "CONFIGURING", "REQUEUED", "REQUEUE_HOLD", "SPECIAL_EXIT", "RESV_DEL_HOLD"), "PENDING"),
    **dict.fromkeys(("RUNNING", "COMPLETING", "SUSPENDED", "STOPPED", "SIGNALING", "STAGE_OUT", "RESIZING"), "RUNNING"),
    "COMPLETED": "COMPLETED",
    "CANCELLED": "CANCELLED",
    **dict.fromkeys(
        ("FAILED", "OUT_OF_MEMORY", "TIMEOUT", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL", "DEADLINE"), "FAILED"
    ),
}
#: After these messages the job may exist although sbatch reported an error.
UNCERTAIN = re.compile(r"timed? ?out|zero bytes|unexpected message|unable to contact|communication|connection", re.I)
SACCT_FIELDS = "JobIDRaw,JobName,State,ExitCode,Submit,Start,End,ElapsedRaw,TotalCPU,MaxRSS,AllocCPUS,ReqMem"


class SchedulerUnavailable(RuntimeError):
    """SLURM did not answer. This says nothing about the job."""


class SubmissionRefused(RuntimeError):
    """SLURM did not accept the job. There is no job."""


class SubmissionUncertain(RuntimeError):
    """A job may or may not exist."""


@dataclass(frozen=True)
class JobReport:
    """What SLURM says about one job. Empty texts mean that it did not say."""

    job_id: str
    name: str
    state: str
    source: str
    reason: str = ""
    exit_code: str = ""
    submitted: str = ""
    started: str = ""
    finished: str = ""
    elapsed_seconds: str = ""
    cpu_time: str = ""
    peak_memory: str = ""
    cpus: str = ""
    requested_memory: str = ""

    @property
    def run_state(self) -> str:
        return STATES.get(self.state, "UNKNOWN")


def _clean_environment() -> dict:
    """Variables such as SBATCH_PARTITION would silently change the approved request."""
    unwanted = ("SBATCH_", "SLURM_", "SQUEUE_", "SACCT_", "SCANCEL_")
    kept = {name: value for name, value in os.environ.items() if not name.startswith(unwanted)}
    return {**kept, "LC_ALL": "C", "SLURM_TIME_FORMAT": "standard"}


class Slurm:
    """The scheduler of this computer. ``commands`` is the folder of the four programs, if they are not on the PATH."""

    def __init__(self, commands: Optional[Path] = None):
        self._commands = commands

    def _run(self, program: str, *arguments: str) -> subprocess.CompletedProcess:
        command = [str(self._commands / program) if self._commands else program, *arguments]
        return subprocess.run(
            command, capture_output=True, text=True, timeout=TIMEOUT, env=_clean_environment(), stdin=subprocess.DEVNULL
        )

    def _ask(self, program: str, *arguments: str) -> subprocess.CompletedProcess:
        """For questions, every failure to answer is the same."""
        try:
            return self._run(program, *arguments)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SchedulerUnavailable(f"{program} gave no answer ({type(error).__name__})") from error

    def submit(self, script: Path) -> str:
        """Submit one script and return the job number."""
        try:
            result = self._run("sbatch", "--parsable", str(script))
        except subprocess.TimeoutExpired as error:
            raise SubmissionUncertain("sbatch gave no answer in time") from error
        except OSError as error:  # the program did not start, so nothing was sent
            raise SubmissionRefused(f"sbatch cannot be started: {error.strerror}") from error
        message = " ".join(result.stderr.split())[:500]
        if result.returncode:
            kind = SubmissionUncertain if UNCERTAIN.search(message) or result.returncode < 0 else SubmissionRefused
            raise kind(message or f"sbatch ended with code {result.returncode} and no message")
        number = result.stdout.strip().split(";")[0]  # 'number' or 'number;cluster'
        if not JOB_ID.fullmatch(number):
            raise SubmissionUncertain("sbatch reported success, but no job number")
        return number

    def query(self, job_id: str) -> Optional[JobReport]:
        """The present state, or None if SLURM has no record. Finished jobs leave squeue after a few minutes."""
        if not JOB_ID.fullmatch(job_id):
            raise ValueError("not a job number")
        reports = self._queue("--jobs", job_id)
        queued = next((report for report in reports or [] if report.job_id == job_id), None)
        # Only the accounting knows exit code and memory, so a finished job is looked up there as well.
        if queued and queued.run_state in ("PENDING", "RUNNING"):
            return queued
        try:
            recorded = self._accounting(job_id)
        except SchedulerUnavailable:
            if reports is None:
                raise
            recorded = None
        if recorded is None and queued is None and reports is None:
            raise SchedulerUnavailable("squeue gave no answer, and the accounting has no record of the job")
        return recorded or queued

    def find(self, name: str) -> List[JobReport]:
        """Jobs with the unique name of one attempt. Needs an answer of both commands, or it would prove nothing."""
        if not JOB_NAME.fullmatch(name):
            raise ValueError("not a job name of this program")
        queued = self._queue("--name", name)
        if queued is None:
            raise SchedulerUnavailable("squeue gave no answer")
        day = f"{name[4:8]}-{name[8:10]}-{name[10:12]}"  # the run was prepared on this day, so no job is older
        recorded = self._records("--name", name, "--starttime", day)
        return list({report.job_id: report for report in [*queued, *recorded] if report.name == name}.values())

    def cancel(self, job_id: str, name: str) -> None:
        """Cancel one job, if number and name belong together."""
        report = self.query(job_id)
        if report is None or report.name != name:
            raise ValueError("the scheduler does not know this job under this name")
        result = self._ask("scancel", "--name", name, job_id)
        if result.returncode:
            raise SchedulerUnavailable(" ".join(result.stderr.split())[:500] or "scancel failed")

    def _queue(self, *choice: str) -> Optional[List[JobReport]]:
        """None if squeue did not answer. An unknown number is an answer: the list is empty."""
        try:
            result = self._ask("squeue", "--me", "--noheader", "--format=%i|%j|%T|%r", *choice)
        except SchedulerUnavailable:
            return None
        if result.returncode:
            return [] if "invalid job id" in result.stderr.lower() else None
        rows = (line.strip().split("|") for line in result.stdout.splitlines())
        return [JobReport(row[0], row[1], row[2], "squeue", reason=row[3]) for row in rows if len(row) == 4]

    def _records(self, *choice: str) -> List[JobReport]:
        result = self._ask("sacct", "--noheader", "--parsable2", f"--format={SACCT_FIELDS}", *choice)
        if result.returncode:
            raise SchedulerUnavailable("sacct gave no answer")
        rows = [line.split("|") for line in result.stdout.splitlines()]
        reports = {}
        for row in rows:
            if len(row) != len(SACCT_FIELDS.split(",")):
                continue
            number, _, step = row[0].partition(".")
            if not step:  # the job itself. 'CANCELLED by 1234' names a person, which is not needed
                state = row[2].split()[0].rstrip("+") if row[2] else ""
                known = ["" if value in ("Unknown", "None") else value for value in row[3:]]
                reports[number] = JobReport(number, row[1], state, "sacct", "", *known)
            elif step == "batch" and number in reports and row[9]:  # the memory is recorded for this step
                reports[number] = JobReport(**{**reports[number].__dict__, "peak_memory": row[9]})
        return list(reports.values())

    def _accounting(self, job_id: str) -> Optional[JobReport]:
        return next((report for report in self._records("--jobs", job_id) if report.job_id == job_id), None)
