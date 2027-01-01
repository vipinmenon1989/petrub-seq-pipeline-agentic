"""The scheduler adapter with invented answers of SLURM. No scheduler is contacted."""

import subprocess

import pytest

from perturbseq_agent import slurm
from perturbseq_agent.slurm import SchedulerUnavailable, Slurm, SubmissionRefused, SubmissionUncertain

NAME = "psa-20270101-100000-abcdef-1"
TIMES = "2027-01-01T10:00:00|2027-01-01T10:01:00|Unknown|60|00:01:00"


class Answers(Slurm):
    """Gives prepared answers: (exit code, output, error), or an exception."""

    def __init__(self, **answers):
        super().__init__()
        self.answers, self.calls = answers, []

    def _run(self, program, *arguments):
        self.calls.append((program, *arguments))
        answer = self.answers.get(program, (0, "", ""))
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(arguments, *answer)


def record(state, code="0:0", number="7", name=NAME, memory=""):
    return f"{number}|{name}|{state}|{code}|{TIMES}|{memory}|4|16G\n"


@pytest.mark.parametrize("output", ["123\n", "123;cluster\n"])
def test_the_job_number_is_read(output, tmp_path):
    assert Answers(sbatch=(0, output, "")).submit(tmp_path / "job") == "123"


@pytest.mark.parametrize(
    "answer, expected",
    [
        ((1, "", "sbatch: error: Invalid partition name specified"), SubmissionRefused),
        (FileNotFoundError(2, "No such file"), SubmissionRefused),
        ((1, "", "Socket timed out on send/recv operation"), SubmissionUncertain),
        ((1, "", "Unable to contact slurm controller (connect failure)"), SubmissionUncertain),
        ((-9, "", ""), SubmissionUncertain),
        ((0, "Submitted", ""), SubmissionUncertain),
        (subprocess.TimeoutExpired("sbatch", 60), SubmissionUncertain),
    ],
)
def test_a_failed_submission_is_refused_or_uncertain(answer, expected, tmp_path):
    with pytest.raises(expected):
        Answers(sbatch=answer).submit(tmp_path / "job")


@pytest.mark.parametrize(
    "state, expected",
    [("PENDING", "PENDING"), ("COMPLETING", "RUNNING"), ("TIMEOUT", "FAILED"), ("NEW_STATE", "UNKNOWN")],
)
def test_states(state, expected):
    queue = (0, f"7|{NAME}|{state}|None\n", "")
    assert Answers(squeue=queue).query("7").run_state == expected


def test_an_ended_job_comes_from_the_accounting():
    text = record("CANCELLED by 1234") + f"7.batch|batch|CANCELLED|0:15|{TIMES}|9G|4|16G\n"
    report = Answers(squeue=(1, "", "Invalid job id specified"), sacct=(0, text, "")).query("7")
    assert (report.state, report.source, report.peak_memory, report.finished) == ("CANCELLED", "sacct", "9G", "")


def test_no_record_is_not_an_answer_about_success():
    gone = (1, "", "slurm_load_jobs error: Invalid job id specified")
    assert Answers(squeue=gone).query("7") is None
    down = (1, "", "Unable to contact slurm controller")
    for answers in ({"squeue": down}, {"squeue": down, "sacct": down}, {"squeue": OSError("gone"), "sacct": down}):
        with pytest.raises(SchedulerUnavailable):
            Answers(**answers).query("7")
    # squeue failed, but the accounting knows the end
    assert Answers(squeue=down, sacct=(0, record("COMPLETED"), "")).query("7").run_state == "COMPLETED"


def test_jobs_are_found_by_their_complete_name():
    answers = Answers(
        squeue=(0, f"7|{NAME}|PENDING|None\n", ""), sacct=(0, record("PENDING") + record("X", name="y"), "")
    )
    assert [job.job_id for job in answers.find(NAME)] == ["7"]
    assert "2027-01-01" in answers.calls[1]
    with pytest.raises(SchedulerUnavailable):  # one answer is missing, so nothing is proved
        Answers(squeue=(0, "", ""), sacct=(1, "", "down")).find(NAME)


def test_only_the_named_job_is_cancelled():
    queue = (0, f"7|{NAME}|RUNNING|None\n", "")
    answers = Answers(squeue=queue)
    answers.cancel("7", NAME)
    assert answers.calls[-1] == ("scancel", "--name", NAME, "7")
    other = Answers(squeue=(0, "7|another-job|RUNNING|None\n", ""))
    with pytest.raises(ValueError):
        other.cancel("7", NAME)
    assert all(call[0] != "scancel" for call in other.calls)


@pytest.mark.parametrize("number", ["", "7 8", "7;ls", "--me", "7_1", "-u root"])
def test_job_numbers_are_checked(number):
    answers = Answers()
    with pytest.raises(ValueError):
        answers.query(number)
    assert answers.calls == []


def test_variables_of_the_shell_cannot_change_the_request(monkeypatch):
    monkeypatch.setenv("SBATCH_PARTITION", "other")
    monkeypatch.setenv("SLURM_JOB_ID", "1")
    assert not {"SBATCH_PARTITION", "SLURM_JOB_ID"} & set(slurm._clean_environment())
