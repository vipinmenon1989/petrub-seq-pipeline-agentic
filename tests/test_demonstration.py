"""The files of docs/demonstration.md: one dataset, one question, and equal settings with and without the agent."""

import json
import re
import shutil
import sys
from pathlib import Path

import check_quality
import h5py
import make_demo_dataset
import pytest
from compare_outputs import CLOSE, DIFFERENT, IDENTICAL, MISSING, compare, main
from simulated_hpc import SimulatedCluster, approve

from perturbseq_agent.launch import JobFolder, container_command
from perturbseq_agent.pipeline_adapter import to_nested
from perturbseq_agent.workspace import Workspace

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "examples" / "demonstration"
PIPELINE = ROOT / "workspace" / "perturbseq-pipeline" / "src"
RESOURCES = {"cpus": 2, "memory_gb": 8, "minutes": 30}


def read(name):
    return json.loads((FOLDER / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    folder = tmp_path_factory.mktemp("data")
    make_demo_dataset.write(folder / "demo_analysis.h5ad", "analysis")
    return folder


def confirmed(space):
    """The program plays the researcher, who accepts every value of the example."""
    turn = read("study.json")
    space.propose_interpretation("demo", turn["question"], fields=turn["fields"], dataset="demo_analysis.h5ad")
    return space.apply_answer("demo", space.confirmation_form("demo"), True, "")


def test_the_dataset_passes_the_default_quality_limits_of_the_pipeline(data):
    with h5py.File(data / "demo_analysis.h5ad") as file:
        counts = file["layers/counts"][:]
    assert counts.shape == (900, 2000) and ((counts > 0).sum(axis=1) >= 1000).all()


@pytest.mark.skipif(not PIPELINE.is_dir(), reason=check_quality.PIPELINE_SKIP)
def test_the_agent_builds_the_configuration_that_was_written_by_hand(data, tmp_path, monkeypatch):
    """Route A and Route B must differ only in the places of their files. Nothing is started."""
    yaml = pytest.importorskip("yaml")
    monkeypatch.syspath_prepend(str(PIPELINE))
    from perturbseq_pipeline.config import Config

    space = Workspace([data], tmp_path / "studies")
    confirmed(space)
    _, _, shown, resolved = space.resolved_configuration("demo", read("runtime.json"))
    assert shown.status["pipeline_validation"] == "PASSED" and set(shown.modules) == {"cell_type", "replicate"}
    by_hand = Config.from_dict(yaml.safe_load((FOLDER / "direct_config.yaml").read_text())).to_dict()
    places = to_nested({"input.h5ad": "", "run.outdir": ""})
    for configuration in (resolved, by_hand):
        for section, values in places.items():
            configuration[section].update(values)
    assert json.dumps(resolved) == json.dumps(by_hand)


@pytest.mark.skipif(sys.platform == "win32", reason="runs need Linux or macOS")
def test_the_study_becomes_an_approved_run_on_the_simulated_cluster(data, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    known = {name: module for name, module in sys.modules.items() if name.startswith("perturbseq_pipeline")}
    cluster = SimulatedCluster(tmp_path / "hpc")
    shutil.copy(data / "demo_analysis.h5ad", cluster.folder / "data")
    cluster.use_pipeline()
    try:
        runs = cluster.executions()
        confirmed(runs.workspace)
        run = runs.prepare("demo", read("runtime.json"), RESOURCES)["run"]
        approve(runs, run)
        runs.submit(run)
        cluster.finish()
        assert runs.status(run)["state"] == "COMPLETED"
        assert runs.results(run)["statements"]["requested_analyses"] == "ALL COMPLETED"
    finally:
        for name in [name for name in sys.modules if name.startswith("perturbseq_pipeline")]:
            del sys.modules[name]
        sys.modules.update(known)


def test_the_direct_run_has_the_isolation_and_threads_of_a_controlled_run(tmp_path):
    text = (FOLDER / "direct_run.sbatch").read_text(encoding="utf-8")
    image = {"kind": "apptainer", "image": {"path": "/i.sif"}, "apptainer": "/a", "python": "python"}
    proposal = {"environment": image, "input": {"path": "/d.h5ad"}, "resources": {"cpus": 2, "gpus": 0}}
    command = container_command(proposal, JobFolder(tmp_path), tmp_path)
    for option in ("--containall", "--no-home", "--cleanenv"):
        assert option in command and option in text
    controlled = dict(value.split("=", 1) for option, value in zip(command, command[1:]) if option == "--env")
    direct = dict(re.findall(r"--env (\w+)=(\S+)", text))
    for name in ("TMPDIR", "GIT_DIR"):  # the default is /tmp, and the image has no Git
        del controlled[name]
    assert controlled.pop("PYTHONPATH") and direct.pop("PYTHONPATH")
    assert direct == controlled
    assert re.findall(r"\b[0-9a-f]{40}\b", text) == [check_quality.PIPELINE_COMMIT]


# --- Comparison of two outputs ---------------------------------------------------------------------------------


def output(folder, value="0.5", file="processed.h5ad", extra=None):
    (folder / "tables").mkdir(parents=True)
    (folder / "logs").mkdir()
    configuration = f"run:\n  outdir: {folder}\n  seed: 0\ninput:\n  h5ad: {folder}/in.h5ad\n{extra or ''}"
    (folder / "logs" / "resolved_config.yaml").write_text(configuration)
    (folder / "tables" / "result.csv").write_text(
        f"gene,log2fc,seconds,note\nG1,{value},{len(str(folder))},{folder}/{file}\n"
    )
    return folder


def test_equal_results_in_other_places_agree(tmp_path, capsys):
    a, b = output(tmp_path / "a"), output(tmp_path / "another_place", value="0.50000000001")
    assert [finding.verdict for finding in compare(a, b)] == [IDENTICAL, CLOSE]
    assert main(a, b, 1e-6) == 0 and "2 of 2 agree" in capsys.readouterr().out


@pytest.mark.parametrize("change", [{"value": "0.51"}, {"value": ""}, {"file": "other.h5ad"}])
def test_other_results_are_reported(tmp_path, change):
    a, b = output(tmp_path / "a"), output(tmp_path / "b", **change)
    assert [finding.verdict for finding in compare(a, b)] == [IDENTICAL, DIFFERENT]
    assert main(a, b, 1e-6) == 1


def test_every_table_is_read_and_measurements_are_left_out(tmp_path, capsys):
    a, b = output(tmp_path / "a", value="0.0"), output(tmp_path / "b", value="-0.0")
    for folder, distance, seconds in ((a, 0.1, 61), (b, 0.9, 75)):
        (folder / "tables" / "distance.tsv").write_text(f"\tG1\nG2\t{distance}\n")
        (folder / "tables" / "quality.csv").write_text(f"metric,value\nruntime_seconds,{seconds}\ncells,9\n")
    found = {finding.name: finding.verdict for finding in compare(a, b)}
    assert found.pop("tables/distance.tsv") == DIFFERENT and set(found.values()) == {IDENTICAL}
    for table in [*a.glob("tables/*"), *b.glob("tables/*")]:
        table.unlink()
    assert main(a, b, 1e-6) == 1 and "No table was found" in capsys.readouterr().out


def test_numbers_with_a_slash_are_not_taken_for_paths(tmp_path):
    a, b = output(tmp_path / "a", value="800/900"), output(tmp_path / "b", value="900/900")
    assert [finding.verdict for finding in compare(a, b)] == [IDENTICAL, DIFFERENT]


def test_another_setting_and_a_missing_table_are_reported(tmp_path):
    a, b = output(tmp_path / "a"), output(tmp_path / "b", extra="cell_type:\n  enabled: true\n")
    (b / "tables" / "result.csv").rename(b / "tables" / "renamed.csv")
    findings = list(compare(a, b))
    assert [finding.verdict for finding in findings] == [DIFFERENT, MISSING, MISSING]
    assert "enabled: true" in findings[0].detail
