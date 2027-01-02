"""The adapter translates and compares. It changes no design and starts no analysis."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from perturbseq_agent import cli
from perturbseq_agent.orchestrator import run
from perturbseq_agent.pipeline_adapter import ConfigurationError, check_with_pipeline, preview, to_nested
from perturbseq_agent.schemas import SchemaError, read_request, read_runtime

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "workspace" / "perturbseq-pipeline" / "src"
needs_pipeline = pytest.mark.skipif(not SOURCE.is_dir(), reason="needs the pipeline clone in workspace/")


def example(name):
    return ROOT / "examples" / f"{name}.json"


def show(request, runtime="runtime/demo", **analysis_settings):
    """Preview an example, optionally with extra analysis settings ('__' stands for '.')."""
    data = json.loads(example(runtime).read_text()) if runtime else {}
    extra = {key.replace("__", "."): value for key, value in analysis_settings.items()}
    if extra:
        data["analysis_settings"] = {**data.get("analysis_settings", {}), **extra}
    return preview(run(*read_request(json.loads(example(request).read_text()))), read_runtime(data))


# Translation


def test_dotted_settings_become_nested_and_keep_their_types():
    values = {"a.flag": True, "a.b.count": 3, "a.b.rate": 0.05, "a.b.name": "3", "c.paths": {"lane.1": "/x"}}
    nested = to_nested(values)
    assert nested == {
        "a": {"flag": True, "b": {"count": 3, "rate": 0.05, "name": "3"}},
        "c": {"paths": {"lane.1": "/x"}},
    }
    assert nested["a"]["flag"] is True and type(nested["a"]["b"]["count"]) is int


@pytest.mark.parametrize("settings", [{"a.b.c": 1, "a.b": {"c": 2}}, {"a": 1, "a.b": 2}, {"a..b": 1}, {"": 1}])
def test_contradictory_or_malformed_settings_are_rejected(settings):
    with pytest.raises(ConfigurationError):
        to_nested(settings)


# The demonstration scenarios


@needs_pipeline
@pytest.mark.parametrize(
    "request_name, section, column",
    [("01_donor_replicates", ("replicate", "unit_column"), "donor_id"),
     ("04_organoid_pools", ("organoid", "design", "pool_column"), "pool_id")],
)  # fmt: skip
def test_the_pipeline_accepts_the_plan_with_its_unit(request_name, section, column):
    result, resolved = show(request_name)
    assert result.status == {
        "biological_request": "AWAITING_APPROVAL",
        "configuration": "COMPLETE",
        "pipeline_validation": "PASSED",
        "input_files": "NOT_CHECKED",
        "scientific_feasibility": "NOT_ESTABLISHED",
        "execution": "NOT_AUTHORIZED",
    }
    for name in section:
        resolved = resolved[name]
    assert resolved == column
    assert Path(result.pipeline_source).is_relative_to(SOURCE), "another pipeline copy was asked"
    assert result.limitations


@pytest.mark.parametrize("name, state", [("02_missing_unit", "NEEDS_CLARIFICATION"), ("03_one_donor", "BLOCKED")])
def test_without_a_plan_there_is_no_configuration(name, state):
    result, resolved = show(name)
    assert result.status["biological_request"] == state
    assert result.status["configuration"] == "NOT_BUILT"
    assert result.configuration is None and resolved is None
    assert result.questions or result.restrictions


def test_missing_runtime_information_is_named():
    result, resolved = show("01_donor_replicates", runtime=None)
    assert result.status["biological_request"] == "AWAITING_APPROVAL"
    assert result.status["configuration"] == "INCOMPLETE"
    assert result.status["pipeline_validation"] == "NOT_CHECKED"
    assert len(result.missing) == 2 and "input.h5ad" in result.missing[0] and "run.outdir" in result.missing[1]
    assert resolved is None


def test_a_conflicting_unit_is_reported_and_not_replaced():
    result, resolved = show("01_donor_replicates", "runtime/conflict")
    assert result.status["configuration"] == "CONFLICTING"
    assert len(result.conflicts) == 1
    assert "'donor_id'" in result.conflicts[0] and "'lane_id'" in result.conflicts[0]
    assert result.origin["replicate.unit_column"] == "plan"
    assert result.configuration is None and resolved is None


@pytest.mark.parametrize(
    "setting",
    [{"replicate": {"unit_column": "lane_id"}}, {"replicate__enabled": False}, {"replicate__enabled": 1}],
    ids=["whole_section", "switched_off", "number_for_a_switch"],
)
def test_other_ways_to_contradict_the_plan(setting):
    result, _ = show("01_donor_replicates", **setting)
    assert result.status["configuration"] == "CONFLICTING" and result.conflicts


def test_a_run_that_stops_early_contradicts_the_plan():
    runtime = read_runtime({"outputs": {"run.stop_after": "qc"}})
    result, _ = preview(run(*read_request(json.loads(example("01_donor_replicates").read_text()))), runtime)
    assert "before the planned analyses" in result.conflicts[0]


def test_several_lanes_are_mentioned_until_the_runtime_file_settles_them():
    """Otherwise the pipeline stops at the start, after the researcher has waited for the job."""
    runtime = json.loads(example("runtime/demo").read_text())
    workflow = run(*read_request(json.loads(example("01_donor_replicates").read_text())))

    def mentioned(**settings):
        inputs = {**runtime["inputs"], **{f"metadata.{name}": value for name, value in settings.items()}}
        result, _ = preview(workflow, read_runtime({**runtime, "inputs": inputs}))
        return any("several lanes" in text for text in result.notices)

    assert mentioned() and mentioned(require_for_multilane=True)
    assert not mentioned(require_for_multilane=False) and not mentioned(file="samples.csv")


# The pipeline's own checks and defaults


@needs_pipeline
def test_modules_outside_the_plan_are_named():
    result, _ = show("01_donor_replicates", ps_score__enabled=True)
    assert result.modules == {
        "cell_type": "plan",
        "replicate": "plan",
        "ps_score": "runtime configuration",
        "enrichment": "pipeline default",
        "meta_analysis": "pipeline default",
    }
    for name in ("ps_score", "enrichment", "meta_analysis"):
        assert any(f"The module '{name}' would also run" in text for text in result.notices)
    assert "Perturbation strength" in result.stages_always_run

    result, _ = show("01_donor_replicates", enrichment__enabled=False, meta_analysis__enabled=False)
    assert set(result.modules.values()) == {"plan"}


@needs_pipeline
@pytest.mark.parametrize(
    "setting, expected",
    [
        ({"cluster__n_pcs": 1}, "cluster.n_pcs must be >= 2"),  # Config.validate
        ({"cluster__n_pc": 30}, "Unknown config key"),  # Config.from_dict
        ({"replicate__min_replicates": "three"}, "replicate.min_replicates should look like 3"),  # adapter
        ({"clusters__n_pcs": 30}, "does not know the sections ['clusters']"),  # adapter
        ({"distance": True}, "distance is a section"),  # adapter
        ({"distance__enabled": "yes"}, "distance.enabled should look like False"),  # adapter
    ],
)
def test_invalid_settings_fail_the_pipeline_check(setting, expected):
    result, resolved = show("01_donor_replicates", **setting)
    assert result.status["pipeline_validation"] == "FAILED" and resolved is None
    assert expected in result.pipeline_message


@needs_pipeline
def test_type_check_agrees_with_the_example_configurations_of_the_pipeline():
    import yaml

    files = sorted((SOURCE.parent / "config").rglob("*.yaml"))
    assert files
    for file in files:
        message = check_with_pipeline(yaml.safe_load(file.read_text()) or {}).message
        assert "should look like" not in message and "is a section" not in message, (file.name, message)


@needs_pipeline
def test_null_switches_a_limit_off():
    result, resolved = show("01_donor_replicates", qc__max_pct_mt=None)
    assert result.status["pipeline_validation"] == "PASSED" and resolved["qc"]["max_pct_mt"] is None


def test_analysis_settings_from_the_runtime_file_are_pointed_out():
    result, _ = show("01_donor_replicates", replicate__min_replicates=2)
    assert any("replicate.min_replicates = 2" in text and "did not review" in text for text in result.notices)


def test_without_the_pipeline_nothing_is_claimed(monkeypatch):
    monkeypatch.setitem(sys.modules, "perturbseq_pipeline", None)  # makes the import fail
    result, resolved = show("01_donor_replicates")
    assert result.status["configuration"] == "COMPLETE"
    assert result.status["pipeline_validation"] == "NOT_CHECKED" and resolved is None
    assert "cannot be imported" in result.pipeline_message and "NOT validated" in result.pipeline_message
    assert cli.main(["plan", str(example("01_donor_replicates"))]) == 0
    assert check_with_pipeline({}).status == "NOT_CHECKED"


# Input and output


@pytest.mark.parametrize(
    "runtime",
    [
        {"inputs": {"replicate.unit_column": "lane_id"}},  # a scientific setting among the file paths
        {"outputs": {"input.h5ad": "x"}},
        {"inputs": {"input.h5ad": None}},
        {"files": {}},
        {"inputs": "x.h5ad"},
        [],
    ],
)
def test_malformed_runtime_files_are_rejected(runtime):
    with pytest.raises(SchemaError):
        read_runtime(runtime)


@needs_pipeline
def test_a_file_is_written_only_on_request_and_never_replaced(tmp_path, capsys):
    from perturbseq_pipeline.config import Config

    target = tmp_path / "config.yaml"
    command = ["preview", str(example("01_donor_replicates")), "--write-config", str(target)]
    assert cli.main(command) == 1 and not target.exists()  # incomplete

    command += ["--runtime", str(example("runtime/demo"))]
    assert cli.main(command) == 0
    assert "NOT been authorized" in target.read_text().splitlines()[0]
    assert Config.from_yaml(target).replicate.unit_column == "donor_id"

    target.write_text("mine")
    assert cli.main(command) == 1 and target.read_text() == "mine"
    assert "No file written" in capsys.readouterr().err


@needs_pipeline
def test_preview_only_reads():
    """In a fresh process: no program, no network, no written file, and no analysis code loaded."""
    script = """
import sys
def guard(event, args):
    if event.startswith(("subprocess.", "socket.", "os.system", "os.exec", "os.posix_spawn", "os.fork")):
        raise RuntimeError("forbidden: " + event)
    if event == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+"):
        raise RuntimeError("forbidden: write " + str(args[0]))
sys.addaudithook(guard)
from perturbseq_agent.cli import main
runtime = sys.argv.pop(1)
codes = [main(["preview", path, "--runtime", runtime]) for path in sys.argv[1:]]
assert codes == [0] * 4, codes
assert "perturbseq_pipeline.config" in sys.modules
assert not {"perturbseq_pipeline.cli", "scanpy", "anndata"} & set(sys.modules)
"""
    files = sorted(str(path) for path in (ROOT / "examples").glob("*.json"))
    done = subprocess.run(
        [sys.executable, "-B", "-c", script, str(example("runtime/demo")), *files],
        env={"PYTHONPATH": f"{ROOT / 'src'}:{SOURCE}"},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.count('"pipeline_validation": "PASSED"') == 2
