"""Proposal, approval, submission, states and results, on a simulated cluster. See scripts/simulated_hpc.py."""

import functools
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import execution_demo
import h5py
import pytest
from simulated_hpc import RESOURCES, STUDY, SimulatedCluster, approve, confirm_study, pipeline_repository, runtime

from perturbseq_agent import cli, execution, job_runner
from perturbseq_agent.execution import EXECUTION_CODES, FAILURES, TRANSITIONS, differences
from perturbseq_agent.execution_text import SAMPLED, AssistantView, proposal_text, results_text, status_text
from perturbseq_agent.launch import read_resources, read_settings
from perturbseq_agent.schemas import SchemaError
from perturbseq_agent.workspace import WorkspaceError

ROOT = Path(__file__).parents[1]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="runs need Linux or macOS")


@pytest.fixture
def imports():
    """The stand-in for the pipeline must not stay for other tests."""
    path, modules = list(sys.path), {n: m for n, m in sys.modules.items() if n.startswith("perturbseq_pipeline")}
    yield
    sys.path[:] = path
    for name in [name for name in sys.modules if name.startswith("perturbseq_pipeline")]:
        del sys.modules[name]
    sys.modules.update(modules)


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    folder = tmp_path_factory.mktemp("pipeline") / "pipeline"
    pipeline_repository(folder)
    return folder


@pytest.fixture
def cluster(tmp_path, imports, pipeline):
    made = SimulatedCluster(tmp_path / "hpc", pipeline)
    made.use_pipeline()
    return made


@pytest.fixture
def runs(cluster):
    made = cluster.executions()
    confirm_study(made)
    return made


def prepared(runs, name="demo", **resources):
    return runs.prepare(STUDY, runtime(name), {**RESOURCES, **resources})["run"]


def approved(runs, name="demo"):
    run = prepared(runs, name)
    approve(runs, run)
    return run


def submitted(runs, name="demo"):
    run = approved(runs, name)
    runs.submit(run)
    return run


def refused(code, function, *arguments):
    with pytest.raises(WorkspaceError) as error:
        function(*arguments)
    assert error.value.code == code
    return error.value


def test_the_demonstration(tmp_path, imports, capsys):
    found = execution_demo.demonstrate(tmp_path / "demo")
    assert found["A"]["states"] == ["APPROVED", "SUBMITTED", "PENDING", "RUNNING", "COMPLETED"]
    assert found["A"]["results"]["missing"] == []
    assert found["B"] == {"code": "NOT_APPROVED", "jobs": 0}
    assert found["C"]["edited"] == found["C"]["code"] == "CHANGED_AFTER_PROPOSAL"
    assert found["C"]["state"] == "AWAITING_APPROVAL" and "environment.image.sha256" in found["C"]["changed"]
    assert found["D"]["failure"]["cause"] == "OUT_OF_MEMORY" and found["D"]["jobs"] == 0
    assert found["E"]["code"] == "ALREADY_SUBMITTED" and found["E"]["jobs"] == 0
    assert found["F"]["during"][0] == "SUBMITTED" and "UNAVAILABLE" in found["F"]["during"][1]
    assert found["F"]["unclear"][:3] == ("UNKNOWN", "SUBMISSION_UNCERTAIN", "PENDING")
    assert found["G"]["statements"]["job"] == "COMPLETED" and found["G"]["statements"]["outputs"] == "INCOMPLETE"
    assert "SIMULATED" in capsys.readouterr().out


# Proposal


def test_a_proposal_names_everything_that_determines_the_run(runs, cluster):
    shown = runs.show(prepared(runs))
    proposal = shown["proposal"]
    assert shown["state"] == "AWAITING_APPROVAL" and shown["approval"] is None
    assert proposal["decisions"]["experimental_unit"] == {"value": "donor_id", "confirmed": "form of the MCP client"}
    assert [analysis["name"] for analysis in proposal["analyses"]] == ["cell_type_analysis", "replicate_pseudobulk"]
    assert proposal["input"] == job_runner.file_identity(cluster.dataset)
    assert proposal["pipeline_commit"] == cluster.settings["pipeline"]["commit"]
    assert proposal["configuration"]["replicate"]["unit_column"] == "donor_id"
    text = proposal_text(shown)
    for part in (proposal["question"][:40], "donor_id", "LIMITATIONS", str(cluster.image), "memory gb: 16"):
        assert part in text
    assert cluster.data["calls"] == []  # preparing asks nobody


def test_another_pipeline_commit_than_the_tested_one_is_named(runs, cluster, monkeypatch):
    """The stand-in for the pipeline has a commit of its own."""
    text = proposal_text(runs.show(prepared(runs))).split("PLEASE CHECK")[1]
    assert "not the one that this program was tested with" in text and "confirmed experimental unit" in text
    monkeypatch.setattr(execution, "TESTED_PIPELINE", cluster.settings["pipeline"]["commit"])
    assert "was tested with" not in proposal_text(runs.show(prepared(runs, "the_tested_one")))


def test_the_same_proposal_is_not_written_twice(runs):
    run = prepared(runs)
    assert prepared(runs) == run and len(runs.list_runs()) == 1
    assert prepared(runs, memory_gb=32) != run
    approve(runs, run)
    assert refused("ALREADY_PREPARED", prepared, runs).details["run"] == run


def test_an_unconfirmed_study_cannot_be_prepared(cluster):
    runs = cluster.executions()
    runs.workspace.propose_interpretation("open", "What does GENE_A do?")
    refused("STUDY_NOT_READY", runs.prepare, "open", runtime("x"), RESOURCES)


def test_outputs_outside_the_approved_folder_are_refused(runs):
    for place in ("../elsewhere", "/etc/x", "a/../../x", "", ".", "with space", "a:b", "a,b", "$(ls)", "a;b"):
        settings = runtime("x")
        settings["outputs"]["run.outdir"] = place
        with pytest.raises((SchemaError, WorkspaceError)):
            runs.prepare(STUDY, settings, RESOURCES)
    assert runs.list_runs() == []


def test_a_link_does_not_lead_out_of_the_output_folder(runs, tmp_path):
    (tmp_path / "private").mkdir()
    (runs.outputs[0] / "link").symlink_to(tmp_path / "private")
    settings = runtime("x")
    settings["outputs"]["run.outdir"] = "link/x"
    refused("OUTPUT_NOT_ALLOWED", runs.prepare, STUDY, settings, RESOURCES)


def test_existing_results_are_never_used_again(runs):
    (runs.outputs[0] / "demo").mkdir()
    (runs.outputs[0] / "demo" / "report.html").write_text("earlier results")
    refused("OUTPUT_NOT_ALLOWED", prepared, runs)


def test_resources_are_numbers_below_the_limits(runs):
    injected = {"cpus": "4\n#SBATCH --account=x"}
    wrong = ({"cpus": 0}, {"cpus": "4"}, {"cpus": True}, {"minutes": 1.5}, {"gpus": -1}, {"partition": "x"}, injected)
    for values in (*wrong, {"memory_gb": 201}):
        with pytest.raises(SchemaError):
            prepared(runs, **values)


def test_wrong_settings_are_refused(cluster):
    right = json.dumps(cluster.settings)
    for group, name, value in (
        ("slurm", "partition", "x --wrap=ls"),
        ("slurm", "account", "x\ny"),
        ("slurm", "command", "ls"),
        ("pipeline", "commit", "main"),
        ("environment", "kind", "docker"),
        ("environment", "image", "relative.sif"),
        ("environment", "image", "/images/a b.sif"),
        ("folders", "runs", None),
        ("limits", "minutes", 0),
    ):
        cluster.settings = json.loads(right)
        cluster.settings[group][name] = value
        cluster.write_settings()
        with pytest.raises(SchemaError):
            read_settings(cluster.settings_file)


def test_a_missing_image_is_an_error_and_nothing_replaces_it(runs, cluster):
    cluster.image.rename(cluster.image.with_name("moved.sif"))
    refused("CONTAINER_NOT_USABLE", prepared, runs)
    cluster.image.write_bytes(b"no image")
    with pytest.raises(SchemaError, match="SIF"):
        prepared(runs)


def test_another_pipeline_version_is_refused(runs, cluster):
    source = cluster.folder / "pipeline/src/perturbseq_pipeline/cli.py"
    source.write_text(source.read_text() + "# edited\n")
    refused("PIPELINE_MISMATCH", prepared, runs)


def test_a_pipeline_folder_without_git_is_refused(runs, cluster):
    (cluster.folder / "pipeline/.git").rename(cluster.folder / "moved")
    refused("PIPELINE_MISMATCH", prepared, runs)


# Approval


def test_only_the_exact_words_approve(runs):
    run = prepared(runs)
    other = prepared(runs, "other")
    for words in ("", "yes", "approve", f"approve {run}", runs.phrase("approve", runs.show(other))):
        refused("APPROVAL_NOT_VALID", runs.approve, run, words, "test")
    refused("NOT_APPROVED", runs.submit, run)


def _edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize("what", ["dataset", "image", "settings", "pipeline version", "study"])
def test_every_change_after_the_approval_ends_it(what, runs, cluster):
    run = approved(runs)
    expected = "CHANGED_AFTER_PROPOSAL"
    if what == "dataset":  # the columns are the same, so the study stays valid, but the file is another one
        cluster.dataset.write_bytes(cluster.dataset.read_bytes() + b"x")
    elif what == "image":
        cluster.image.write_bytes(cluster.image.read_bytes() + b"x")
    elif what == "settings":
        cluster.settings["slurm"]["partition"] = "other"
        cluster.write_settings()
        runs = cluster.executions()
    elif what == "pipeline version":
        _edit(cluster.folder / "pipeline/src/perturbseq_pipeline/cli.py", "SIMULATED PIPELINE", "ANOTHER PIPELINE")
        expected = "PIPELINE_MISMATCH"
    else:
        fields = {"objective": {"value": "Something else", "source": "suggested", "reason": "test"}}
        runs.workspace.propose_interpretation(STUDY, message="Another aim", fields=fields)
        runs.workspace.apply_answer(STUDY, runs.workspace.confirmation_form(STUDY), True, "")
    refused(expected, runs.submit, run)
    assert cluster.calls("sbatch") == 0
    if expected == "CHANGED_AFTER_PROPOSAL":
        assert runs.show(run)["state"] == "AWAITING_APPROVAL" and runs.show(run)["approval"] is None


def test_another_installation_of_the_same_version_ends_an_approval(runs, cluster, tmp_path, monkeypatch):
    """An installed package has no commit. Its code has to count, because it writes the job script."""
    package = tmp_path / "installed" / "perturbseq_agent"
    shutil.copytree(Path(execution.__file__).parent, package, ignore=shutil.ignore_patterns("__pycache__"))
    identity = functools.lru_cache(execution._agent_identity.__wrapped__)
    monkeypatch.setattr(execution, "__file__", str(package / "execution.py"))
    monkeypatch.setattr(execution, "_agent_identity", identity)
    run = approved(runs)
    agent = runs.show(run)["proposal"]["agent"]
    assert agent["commit"] is None and agent["code_sha256"] in proposal_text(runs.show(run))
    _edit(package / "launch.py", "#SBATCH --no-requeue", "#SBATCH --requeue")
    identity.cache_clear()
    refused("CHANGED_AFTER_PROPOSAL", runs.submit, run)
    assert cluster.calls("sbatch") == 0


def test_an_edited_manifest_or_approval_is_refused(runs):
    run = approved(runs)
    _edit(runs.runs / run / "state.json", '"attempt": 1', '"attempt": 2')
    refused("NOT_APPROVED", runs.submit, run)
    _edit(runs.runs / run / "manifest.json", '"cpus": 4', '"cpus": 8')
    for function in (runs.show, runs.submit, runs.status):
        refused("CHANGED_AFTER_PROPOSAL", function, run)


def test_unknown_runs(runs):
    for run in ("", "..", "../studies", "20270101-000000-abcdef", "x; ls"):
        for function in (runs.show, runs.submit, runs.status, runs.results):
            refused("RUN_NOT_FOUND", function, run)


# Submission


def test_the_job_script_starts_the_container_with_the_necessary_folders_only(runs, cluster):
    run = approved(runs)
    before = sorted(cluster.folder.rglob("*"))
    script = runs.dry_run(run)["script"]
    assert sorted(cluster.folder.rglob("*")) == before and cluster.data["calls"] == []
    runs.submit(run)
    job = runs.runs / run / "attempts/1/job"
    assert (job / "job.sbatch").read_text() == script
    options = dict(re.findall(r"^#SBATCH --([\w-]+)=(.*)$", script, re.MULTILINE))
    assert (options["cpus-per-task"], options["mem"], options["time"]) == ("4", "16G", "01:00:00")
    assert options["export"] == "NONE" and "#SBATCH --no-requeue" in script and "gres" not in options
    for option in ("--containall", "--no-home", "--cleanenv", f"{cluster.dataset}:{cluster.dataset}:ro"):
        assert option in script
    assert "--nv" not in script and f"{Path.home()}:" not in script and script.count("--bind") == 5
    assert sys.executable not in script
    command = json.loads((job / "job.json").read_text())["arguments"]
    assert command[:3] == ["-m", "perturbseq_pipeline.cli", "run"]


def test_a_gpu_is_requested_only_if_wanted(runs):
    script = runs.dry_run(prepared(runs, gpus=1))["script"]
    assert "#SBATCH --gres=gpu:1" in script and "--nv" in script


def test_an_existing_python_is_possible_only_if_the_settings_say_so(runs, cluster):
    cluster.settings["environment"] = {"kind": "python", "python": sys.executable}
    cluster.write_settings()
    runs = cluster.executions()
    shown = runs.show(prepared(runs))
    assert "WITHOUT a container" in proposal_text(shown)
    approve(runs, shown["run"])
    runs.submit(shown["run"])
    cluster.finish()
    assert runs.status(shown["run"])["state"] == "COMPLETED"
    assert runs.results(shown["run"])["statements"]["outputs"] == "COMPLETE"


def test_a_refused_submission_is_a_failure_without_a_job(runs, cluster):
    run = approved(runs)
    cluster.mode("refuse")
    status = runs.submit(run)
    assert status["state"] == "FAILED" and status["failure"]["cause"] == "SUBMISSION_REFUSED"
    assert "not available" in status["attempt"]["message"]


def test_an_interrupted_submission_is_found_again(runs, cluster, monkeypatch):
    run = approved(runs)

    def stop(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(runs.scheduler, "submit", stop)
        with pytest.raises(KeyboardInterrupt):
            runs.submit(run)
    again = cluster.executions()  # a new process
    refused("SUBMISSION_UNCERTAIN", again.submit, run)
    assert again.status(run)["state"] == "UNKNOWN" and cluster.calls("sbatch") == 0


def test_an_interruption_before_the_scheduler_is_asked_can_be_repeated(runs, cluster, monkeypatch):
    run = approved(runs)

    def stop(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(execution, "job_script", stop)
        with pytest.raises(KeyboardInterrupt):
            runs.submit(run)
    assert runs.show(run)["state"] == "APPROVED"
    assert runs.submit(run)["state"] == "SUBMITTED"
    assert len(list((runs.runs / run / "attempts").glob("1-interrupted-*"))) == 1


def test_a_lost_submission_is_closed_by_the_researcher_only(runs, cluster):
    run = approved(runs)
    cluster.mode("lost")
    assert runs.submit(run)["state"] == "UNKNOWN"
    words = runs.phrase("no job", runs.show(run))
    cluster.mode("down")
    refused("SUBMISSION_UNCERTAIN", runs.give_up, run, words)
    cluster.mode("normal")
    refused("APPROVAL_NOT_VALID", runs.give_up, run, "no job")
    assert runs.give_up(run, words)["failure"]["cause"] == "NOT_SUBMITTED"
    # If the job appears after all, it does nothing.
    description = runs.runs / run / "attempts/1/job/job.json"
    assert job_runner.main(str(description)) == 85


def test_a_found_job_cannot_be_declared_lost(runs, cluster):
    run = approved(runs)
    cluster.mode("unclear")
    runs.submit(run)
    cluster.mode("normal")
    refused("APPROVAL_NOT_VALID", runs.give_up, run, runs.phrase("no job", runs.show(run)))
    assert runs.show(run)["attempts"][0]["job_id"] == "1001"


# States and failures


def test_missing_accounting_is_not_a_success(runs, cluster):
    run = submitted(runs)
    cluster.finish()
    cluster.mode("no accounting")
    status = runs.status(run)
    assert status["state"] == "UNKNOWN" and "not a completion" in status["scheduler_answer"]
    refused("NOT_FINISHED", runs.results, run)
    refused("ALREADY_SUBMITTED", runs.submit, run)
    cluster.mode("normal")
    assert runs.status(run)["state"] == "COMPLETED"


@pytest.mark.parametrize(
    "state, code, cause",
    [
        ("OUT_OF_MEMORY", "0:125", "OUT_OF_MEMORY"),
        ("TIMEOUT", "0:0", "TIMEOUT"),
        ("NODE_FAIL", "1:0", "NODE_FAILURE"),
        ("FAILED", "255:0", "CONTAINER_START_FAILED"),
        ("FAILED", "83:0", "CONTAINER_MISSING"),
        ("FAILED", "42:0", "UNEXPECTED_EXIT"),
    ],
)
def test_failures_have_a_cause_and_next_steps(state, code, cause, runs, cluster):
    run = submitted(runs)
    cluster.finish(state, code)
    status = runs.status(run)
    assert status["state"] == "FAILED" and status["failure"]["cause"] == cause
    assert status["failure"]["what_you_can_do"] in status_text(status)
    assert runs.results(run)["statements"]["pipeline"] == "NOT FINISHED"
    assert cluster.calls("sbatch") == 1


@pytest.mark.parametrize(
    "change, cause",
    [
        (lambda c: c.dataset.unlink(), "INPUT_MISSING"),
        (lambda c: c.dataset.write_bytes(b"other"), "INPUT_CHANGED"),
        (lambda c: c.image.unlink(), "CONTAINER_MISSING"),
        (lambda c: c.image.write_bytes(b"SIF_MAGIC"), "CONTAINER_CHANGED"),
        (lambda c: (c.folder / "bin/apptainer").unlink(), "APPTAINER_MISSING"),
        (lambda c: next(c.folder.glob("runs/*/attempts/1/job/config.yaml")).write_text("{}"), "CONFIGURATION_CHANGED"),
    ],
)
def test_a_change_while_the_job_waits_stops_it(change, cause, runs, cluster):
    run = submitted(runs)
    change(cluster)
    cluster.finish()
    status = runs.status(run)
    assert status["failure"]["cause"] == cause
    assert list(next(runs.outputs[0].glob("demo/*")).iterdir()) == []  # the pipeline was not started


def test_an_error_of_the_pipeline(runs, cluster):
    run = submitted(runs, "broken")
    cluster.finish()
    assert runs.status(run)["failure"]["cause"] == "PIPELINE_FAILED"
    found = runs.results(run)
    assert found["statements"]["process"] == "exit code 1" and found["stages"]["perturbation"] == "completed"
    assert found["analyses"]["replicate_pseudobulk"]["state"] == "not reached"


def test_another_attempt_needs_another_approval_and_keeps_the_first(runs, cluster):
    run = submitted(runs, "broken")
    cluster.finish()
    runs.status(run)
    first = sorted(path for path in runs.outputs[0].rglob("*") if path.is_file())
    refused("NOT_APPROVED", runs.submit, run)
    approve(runs, run)
    assert runs.submit(run)["attempt"]["number"] == 2
    cluster.finish()
    runs.status(run)
    assert all(path.is_file() for path in first)
    assert [attempt["job_id"] for attempt in runs.show(run)["attempts"]] == ["1001", "1002"]


def test_a_completed_run_is_not_repeated(runs, cluster):
    run = submitted(runs)
    cluster.finish()
    runs.status(run)
    refused("ALREADY_SUBMITTED", runs.submit, run)
    refused("APPROVAL_NOT_VALID", approve, runs, run)


def test_cancelling_needs_the_words_and_the_own_job(runs, cluster):
    run = prepared(runs)
    refused("NO_ACTIVE_JOB", runs.cancel, run, "cancel")
    approve(runs, run)
    runs.submit(run)
    words = runs.phrase("cancel", runs.show(run))
    refused("APPROVAL_NOT_VALID", runs.cancel, run, "cancel")
    data = cluster.data
    data["jobs"][0]["name"] = "job-of-somebody-else"
    cluster._save(data)
    refused("NO_ACTIVE_JOB", runs.cancel, run, words)
    assert cluster.calls("scancel") == 0
    data["jobs"][0]["name"] = f"psa-{run}-1"
    cluster._save(data)
    cluster.mode("down")
    refused("SCHEDULER_UNAVAILABLE", runs.cancel, run, words)
    cluster.mode("normal")
    assert runs.cancel(run, words)["state"] == "CANCELLED"


def test_a_half_written_record_is_not_a_result(runs, cluster):
    run = submitted(runs)
    cluster.finish()
    runs.status(run)
    (record,) = runs.outputs[0].glob("demo/*/logs/run_manifest.json")
    record.write_text('{"outputs": {')
    found = runs.results(run)
    assert found["statements"]["outputs"] == "INCOMPLETE" and "logs/run_manifest.json" in found["missing"]


def test_results_name_versions_and_interpret_nothing(runs, cluster):
    run = submitted(runs)
    cluster.finish()
    runs.status(run)
    found = runs.results(run)
    assert found["provenance"]["peak_memory"] == "9G" and found["provenance"]["input_unchanged_at_the_end"] is True
    assert found["provenance"]["pipeline_commit"] == cluster.settings["pipeline"]["commit"]
    assert found["statements"]["scientific_findings"] == "NOT INTERPRETED"
    assert "report.html" in results_text(found)
    saved = json.loads((runs.runs / run / "attempts/1/results.json").read_text())
    assert {**saved, "files_not_shown": 0} == found


def test_the_saved_list_of_files_is_complete(runs, cluster, monkeypatch):
    run = submitted(runs)
    cluster.finish()
    runs.status(run)
    figures = Path(runs.results(run)["location"]) / "figures"
    figures.mkdir(exist_ok=True)
    (figures / "one_gene.png").write_bytes(b"figure")
    monkeypatch.setattr(execution, "MAX_FILES", 3)
    found = runs.results(run)
    saved = json.loads((runs.runs / run / "attempts/1/results.json").read_text())["files"]
    assert len(found["files"]) == 3 and len(saved) == 3 + found["files_not_shown"]
    assert "figures/one_gene.png" in [file["name"] for file in saved]
    assert not any(file["name"].startswith("figures/") for file in found["files"])


def test_transitions_and_documented_codes():
    assert TRANSITIONS["COMPLETED"] == ()
    assert {state for targets in TRANSITIONS.values() for state in targets} <= set(TRANSITIONS)
    assert set(job_runner.EXIT_CODES.values()) <= set(FAILURES)
    source = Path(execution.__file__).read_text(encoding="utf-8")
    assert set(re.findall(r'ExecutionError\(\s*"([A-Z_]+)"', source)) == set(EXECUTION_CODES)
    assert differences({"a": {"b": 1}, "c": [1]}, {"a": {"b": 2}, "c": [1], "d": 1}) == ["a.b", "d"]


def test_large_files_are_sampled(tmp_path):
    path = tmp_path / "large"
    path.write_bytes(bytes(range(256)) * 1024 * 300)
    sample = job_runner.file_identity(path, job_runner.SAMPLE)
    assert job_runner.same_file(sample, job_runner.file_identity(path, job_runner.SAMPLE))
    with open(path, "r+b") as file:
        file.seek(-1, 2)
        file.write(b"x")
    assert not job_runner.same_file(sample, job_runner.file_identity(path, job_runner.SAMPLE))


# What an assistant sees, and the command line


def test_the_proposal_says_whether_the_whole_dataset_was_compared(runs, monkeypatch):
    shown = runs.show(prepared(runs, "whole"))
    assert shown["proposal"]["input"]["method"] == job_runner.FULL
    assert shown["proposal"]["environment"]["image"]["method"] == job_runner.FULL
    assert SAMPLED not in proposal_text(shown)
    monkeypatch.setattr(job_runner, "FULL_BELOW", 10)  # as if the files were very large
    shown = runs.show(prepared(runs, "sampled"))
    assert shown["proposal"]["input"]["method"] == job_runner.SAMPLE and "not of the whole file" in job_runner.SAMPLE
    assert shown["proposal"]["environment"]["image"]["method"] == job_runner.FULL
    assert SAMPLED in proposal_text(shown)
    assert AssistantView(runs).inspect(shown["run"])["input"]["method"] == job_runner.SAMPLE


def test_the_four_situations_of_a_request_to_run(runs, cluster, capsys):
    """The situations A to D in evals/README.md, as an assistant meets them."""
    view = AssistantView(runs)
    # A. Not enabled: without settings, the command does not start
    with pytest.raises(SystemExit):
        cli.main(["run", "submit", "any"])
    assert "--settings" in capsys.readouterr().err
    # B. Enabled, and the study is confirmed, but nobody approved the run
    run = prepared(runs)
    assert view.inspect(run)["approved"] is False
    refused("NOT_APPROVED", view.submit, run)
    assert cluster.data["calls"] == []
    # C. Exactly this attempt is approved
    approve(runs, run)
    assert view.inspect(run)["approved"] is True
    assert view.submit(run)["state"] == "SUBMITTED"
    assert view.inspect(run)["resources"] == RESOURCES
    # D. The approval was used ...
    assert view.inspect(run)["approved"] is False
    refused("ALREADY_SUBMITTED", view.submit, run)
    # ... or ended, because something changed
    other = approved(runs, "other")
    with open(cluster.dataset, "ab") as file:
        file.write(b"x")
    refused("CHANGED_AFTER_PROPOSAL", view.submit, other)
    assert view.inspect(other)["approved"] is False
    refused("NOT_APPROVED", view.submit, other)
    assert len(cluster.data["jobs"]) == 1


def test_an_assistant_sees_no_folders_accounts_or_labels(runs, cluster):
    view = AssistantView(runs)
    shown = view.prepare(STUDY, runtime("demo"), RESOURCES)
    run = shown["run"]
    approve(runs, run)
    cluster.mode("refuse")
    refusal = view.submit(run)
    cluster.mode("normal")
    approve(runs, run)
    answers = [shown, refusal, view.inspect(run), view.submit(run)]
    cluster._change(reason="ReqNodeNotAvail, UnavailableNodes:secret-node")
    answers.append(view.status(run))
    assert answers[-1]["attempt"]["scheduler"]["reason"] == "ReqNodeNotAvail"
    assert "secret-node" in runs.status(run)["attempt"]["scheduler"]["reason"]
    cluster.finish()
    answers += [view.status(run), view.results(run)]
    text = json.dumps(answers)
    for private in (str(cluster.folder), "nobody", '"simulated"', "Requested node configuration", "secret-node"):
        assert private not in text
    assert not re.search(r"\bD[123]\b", text)
    assert answers[-1]["location"].startswith("demo/") and answers[0]["input"]["path"] == "screen.h5ad"
    assert not hasattr(view, "approve") and not hasattr(view, "cancel")


def test_an_assistant_can_follow_a_run_whose_donors_are_numbers(cluster):
    with h5py.File(cluster.dataset, "a") as file:
        for number in range(3):
            file["obs/donor_id/categories"][number] = str(number + 1)
    runs = cluster.executions()
    confirm_study(runs)
    view = AssistantView(runs)
    run = view.prepare(STUDY, runtime("demo"), {**RESOURCES, "cpus": 2})["run"]
    assert view.inspect(run)["resources"]["cpus"] == 2
    approve(runs, run)
    assert view.submit(run)["state"] == "SUBMITTED"
    cluster.finish()
    assert view.status(run)["state"] == "COMPLETED" and view.results(run)["attempt"] == 1


def test_an_error_text_of_the_pipeline_stays_with_the_researcher(runs, cluster):
    run = submitted(runs, "incomplete")
    cluster.finish()
    runs.status(run)
    assert "SIMULATED failure" in results_text(runs.results(run))
    shown = AssistantView(runs).results(run)
    assert "SIMULATED failure" not in json.dumps(shown) and "in a terminal" in json.dumps(shown["analyses"])


def command(*arguments):
    return cli.main(["run", *map(str, arguments)])


def test_the_command_line_from_the_proposal_to_the_results(runs, cluster, tmp_path, capsys, monkeypatch):
    options = ["--settings", cluster.settings_file]
    (tmp_path / "runtime.json").write_text(json.dumps(runtime("demo")))
    resources = ["--cpus", 4, "--memory-gb", 16, "--minutes", 60]
    assert command("prepare", STUDY, *options, "--runtime", tmp_path / "runtime.json", *resources, "--json") == 0
    run = json.loads(capsys.readouterr().out)["run"]

    assert command("approve", run, *options) == 2  # no terminal, for example an assistant
    assert "needs a person" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    assert command("approve", run, *options) == 2
    capsys.readouterr()
    monkeypatch.setattr("builtins.input", lambda question: re.search(r"'(.+?)'", question)[1])
    assert command("approve", run, *options) == 0
    assert "LIMITATIONS" in capsys.readouterr().out
    assert runs.show(run)["approval"]["via"] == "terminal"

    assert command("submit", run, *options, "--dry-run") == 0
    assert "DRY RUN" in capsys.readouterr().out and cluster.calls("sbatch") == 0
    assert command("submit", run, *options) == 0
    capsys.readouterr()
    assert command("submit", run, *options, "--json") == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "ALREADY_SUBMITTED"
    cluster.finish()
    for action in ("status", "results", "show", "list"):
        arguments = [] if action == "list" else [run]
        assert command(action, *arguments, *options) == 0
        assert "COMPLETED" in capsys.readouterr().out


def test_documented_codes_and_causes():
    page = (ROOT / "docs/execution.md").read_text(encoding="utf-8")
    table = page.split("### Error codes")[1].split("\n## ")[0]
    assert dict(re.findall(r"^\| `([A-Z_]+)` \| (.+?) \|$", table, re.MULTILINE)) == EXECUTION_CODES
    assert all(f"`{cause}`" in page for cause in FAILURES)


def test_example_settings_are_valid():
    for path in (ROOT / "examples/execution").glob("settings*.json"):
        assert read_settings(path).limits.cpus


# The real pipeline configuration. Nothing is run.


def test_the_real_configuration_is_written_without_a_change(tmp_path, imports):
    pytest.importorskip("perturbseq_pipeline", reason="needs the pipeline clone in workspace/", exc_type=ImportError)
    cluster = SimulatedCluster(tmp_path / "hpc")
    clone = ROOT / "workspace/perturbseq-pipeline"
    commit = subprocess.run(["git", "-C", clone, "rev-parse", "HEAD"], capture_output=True, text=True)
    cluster.settings["pipeline"] = {"folder": str(clone.resolve()), "commit": commit.stdout.strip()}
    cluster.write_settings()
    runs = cluster.executions()
    confirm_study(runs)
    run = approved(runs)
    runs.submit(run)  # the simulated sbatch only notes the job; it is never started
    job = runs.runs / run / "attempts/1/job"
    from perturbseq_pipeline.config import Config

    written = json.loads(json.dumps(Config.from_yaml(job / "config.yaml").to_dict()))
    assert written == runs.show(run)["proposal"]["configuration"]
    assert (job / "pipeline/src/perturbseq_pipeline/cli.py").is_file()


def test_limits_of_resources():
    limits = read_resources({"cpus": 8, "memory_gb": 8, "minutes": 8})
    assert read_resources({"cpus": 8, "memory_gb": 1, "minutes": 1}, limits).gpus == 0
    with pytest.raises(SchemaError):
        read_resources({"cpus": 8, "memory_gb": 1, "minutes": 1, "gpus": 1}, limits)
