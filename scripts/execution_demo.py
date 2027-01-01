"""Seven situations of a controlled execution, on a SIMULATED cluster. Needs no SLURM, no container and no AI model.

    python scripts/execution_demo.py scratch/execution_demo

The controller, the proposal, the approval rules, the job script and the checks inside the job are the real ones. The
scheduler, Apptainer, the pipeline, the dataset and the researcher are played by scripts/simulated_hpc.py.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

from simulated_hpc import RESOURCES, STUDY, SimulatedCluster, approve, confirm_study, runtime

from perturbseq_agent.execution import ExecutionError


def _situation(title: str, *lines: str) -> None:
    print(f"\n{title}")
    for name, line in zip(("Requested", "Attempted", "Software", "Why"), lines):
        print(f"  {name + ':':<11}{line}")


def _refusal(function: Callable[..., Any], *arguments: Any) -> ExecutionError:
    try:
        function(*arguments)
    except ExecutionError as error:
        return error
    raise AssertionError("this step should have been refused")


def demonstrate(folder: Path) -> Dict[str, Any]:
    """Run all situations. Returns what happened, so that a test can compare it."""
    cluster = SimulatedCluster(folder)
    cluster.use_pipeline()
    runs = cluster.executions()
    confirm_study(runs)
    found: Dict[str, Any] = {}

    def prepared(name: str, approved: bool = True) -> str:
        run = runs.prepare(STUDY, runtime(name), RESOURCES)["run"]
        if approved:
            approve(runs, run)
        return run

    def statements(run: str) -> str:
        return ", ".join(f"{name}: {value}" for name, value in runs.results(run)["statements"].items())

    print("EVERYTHING BELOW IS SIMULATED: no job, no container, no analysis, no AI model.")

    run = prepared("success")
    states: List[str] = [runs.show(run)["state"], runs.submit(run)["state"], runs.status(run)["state"]]
    cluster.start()
    states.append(runs.status(run)["state"])
    cluster.finish()
    states.append(runs.status(run)["state"])
    found["A"] = {"states": states, "results": runs.results(run)}
    _situation(
        "A. Successful execution",
        "run the approved analysis",
        "submit, then ask for the state three times",
        " > ".join(states) + f"\n             {statements(run)}",
        "the states come from the scheduler, the results from the records of the pipeline",
    )

    run = prepared("unapproved", approved=False)
    calls = cluster.calls("sbatch")
    error = _refusal(runs.submit, run)
    found["B"] = {"code": error.code, "jobs": cluster.calls("sbatch") - calls}
    _situation(
        "B. Submission before approval",
        "only a proposal",
        "submit it at once",
        f"refused, {error.code}. The scheduler was not called",
        "a confirmed study is an agreement about biology, not about using the cluster",
    )

    run = prepared("changed")
    manifest = runs.runs / run / "manifest.json"
    original = manifest.read_text(encoding="utf-8")
    manifest.write_text(original.replace('"memory_gb": 16', '"memory_gb": 160'), encoding="utf-8")
    edited = _refusal(runs.submit, run)
    manifest.write_text(original, encoding="utf-8")
    cluster.image.write_bytes(cluster.image.read_bytes() + b"another version")
    error = _refusal(runs.submit, run)
    found["C"] = {"edited": edited.code, "code": error.code, "changed": error.details["changed"]}
    found["C"]["state"] = runs.show(run)["state"]
    _situation(
        "C. Something is changed after the approval",
        "the run as it was shown",
        "submit with an edited configuration, then with another image",
        f"refused twice, {error.code}. Changed: {', '.join(error.details['changed'])}. "
        f"State: {found['C']['state']}, the approval has ended",
        "an approval belongs to one exact execution",
    )

    run = prepared("memory")
    runs.submit(run)
    cluster.finish("OUT_OF_MEMORY", "0:125", "16G")
    status = runs.status(run)
    calls = cluster.calls("sbatch")
    error = _refusal(runs.submit, run)
    found["D"] = {"failure": status["failure"], "again": error.code, "jobs": cluster.calls("sbatch") - calls}
    _situation(
        "D. The job needs too much memory",
        "a run with 16 GB",
        "explain the failure, and submit again",
        f"{status['failure']['cause']}, peak {status['attempt']['scheduler']['peak_memory']}. "
        f"Second submission refused, {error.code}",
        "more memory is another request, so a person decides. Nothing is repeated automatically",
    )

    run = prepared("twice")
    job = runs.submit(run)["attempt"]["job_id"]
    calls = cluster.calls("sbatch")
    error = _refusal(runs.submit, run)
    found["E"] = {"code": error.code, "jobs": cluster.calls("sbatch") - calls, "job": job}
    _situation(
        "E. The same run is submitted twice",
        "one run",
        "submit again, for example after a lost connection",
        f"refused, {error.code}: {error}",
        "two jobs would use the cluster twice, and could write into the same results",
    )

    cluster.mode("down")
    during = runs.status(run)
    cluster.mode("normal")
    after = runs.status(run)
    cluster.finish()
    runs.status(run)
    run = prepared("unclear")
    cluster.mode("unclear")
    unclear = runs.submit(run)
    refused = _refusal(runs.submit, run)
    cluster.mode("normal")
    recovered = runs.status(run)
    found["F"] = {
        "during": (during["state"], during["scheduler_answer"]),
        "after": after["state"],
        "unclear": (unclear["state"], refused.code, recovered["state"], recovered["attempt"]["job_id"]),
    }
    _situation(
        "F. The scheduler does not answer for some time",
        "the state of a run, and later another submission",
        "ask during the interruption; submit while the answer gets lost",
        f"state {during['state']} is kept and marked as not current; afterwards {after['state']}.\n"
        f"             Lost answer: {unclear['state']}, a new submission is refused ({refused.code}), then the job "
        f"{recovered['attempt']['job_id']} is found by its name",
        "no answer is neither a failure nor a success",
    )
    cluster.finish()
    runs.status(run)

    run = prepared("incomplete")
    runs.submit(run)
    cluster.finish()
    runs.status(run)
    found["G"] = results = runs.results(run)
    _situation(
        "G. The job is completed, but an analysis is not",
        "two analyses",
        "list the results",
        f"{statements(run)}\n             Missing: {', '.join(results['missing'])}",
        "the pipeline continues after a failed optional stage, so 'COMPLETED' says nothing about it",
    )
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    target = Path(sys.argv[1]).resolve()
    if target.exists():
        sys.exit(f"{target} exists. Choose a new folder")
    demonstrate(target)
