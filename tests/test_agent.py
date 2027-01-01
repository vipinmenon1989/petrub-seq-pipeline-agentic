"""The agent plans, asks or refuses. It never substitutes and never executes."""

import copy
import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

from perturbseq_agent import cli
from perturbseq_agent.capabilities import CAPABILITIES
from perturbseq_agent.orchestrator import run
from perturbseq_agent.planner import build_plan, modules_for
from perturbseq_agent.schemas import Availability, SchemaError, read_request
from perturbseq_agent.state import State, WorkflowState

ROOT = Path(__file__).parents[1]
DONORS, NO_UNIT, ONE_DONOR, POOLS = (
    json.loads((ROOT / "examples" / f"{name}.json").read_text())
    for name in ("01_donor_replicates", "02_missing_unit", "03_one_donor", "04_organoid_pools")
)


def decide(request, question=None, columns=None, **dataset):
    """Run a request after changing some of its fields."""
    request = copy.deepcopy(request)
    request["question"].update(question or {})
    for name, change in (columns or {}).items():
        request["dataset"]["columns"].setdefault(name, {}).update(change)
    request["dataset"].update(dataset)
    return run(*read_request(request))


def steps(workflow):
    return [step.capability for step in workflow.plan.steps]


# The four demonstration scenarios


def test_three_donors_give_a_plan_across_donors():
    workflow = decide(DONORS)
    assert workflow.current is State.AWAITING_APPROVAL
    assert steps(workflow) == ["cell_type_analysis", "replicate_pseudobulk"]
    assert workflow.plan.experimental_unit == "donor_id"
    assert workflow.plan.pipeline_settings["replicate.unit_column"] == "donor_id"
    assert workflow.plan.pipeline_settings["cell_type.annotation.column"] == "cell_type"


def test_missing_unit_is_asked_for():
    workflow = decide(NO_UNIT)
    assert (workflow.current, workflow.plan) == (State.NEEDS_CLARIFICATION, None)
    assert len(workflow.questions) == 1 and "independent experimental units" in workflow.questions[0]
    assert [text.split(" ")[0] for text in workflow.other_possible_analyses] == ["cell_type_analysis"]


def test_one_donor_on_four_lanes_is_blocked():
    workflow = decide(ONE_DONOR)
    assert (workflow.current, workflow.plan) == (State.BLOCKED, None)
    assert "'donor_id' has 1 independent unit(s)" in workflow.restrictions[0]
    assert "not evidence of no effect" in workflow.restrictions[0]


def test_pools_give_a_restricted_pool_level_plan():
    workflow = decide(POOLS)
    assert workflow.current is State.AWAITING_APPROVAL
    assert steps(workflow) == ["cell_type_analysis", "organoid_composition"]
    assert workflow.plan.steps[-1].evidence_level.startswith("pool level")
    assert workflow.plan.pipeline_settings["organoid.design.pool_column"] == "pool_id"
    assert any("do not show reproducibility across donors" in text for text in workflow.plan.limitations)


# Experimental units are never substituted


@pytest.mark.parametrize(
    "question, columns, expected",
    [
        ({"experimental_unit": "donr_id"}, {}, "'donr_id' is not a column"),
        ({}, {"donor_id": {"n_missing": 10}}, "10 cells have no value in 'donor_id'"),
        ({}, {"donor_id": {"n_missing": None}}, "Is 'donor_id' complete"),
        ({}, {"donor_id": {"n_unique": None}}, "How many different units"),
    ],
    ids=["absent", "incomplete", "completeness_unknown", "number_unknown"],
)
def test_unusable_unit_is_a_question(question, columns, expected):
    workflow = decide(DONORS, question, columns)
    assert (workflow.current, workflow.plan) == (State.NEEDS_CLARIFICATION, None)
    assert len(workflow.questions) == 1 and expected in workflow.questions[0]


def test_declared_lane_is_accepted_with_a_warning():
    workflow = decide(ONE_DONOR, {"experimental_unit": "lane_id"})
    assert workflow.plan.experimental_unit == "lane_id"
    assert any("not biological replication" in text for text in workflow.plan.limitations)


def test_composition_does_not_accept_donors_as_pools():
    workflow = decide(POOLS, {"experimental_unit": "donor_id"})
    assert workflow.current is State.NEEDS_CLARIFICATION
    assert "'donor_id' is described as 'donor'" in workflow.questions[0]


@pytest.mark.parametrize(
    "both, state",
    [(0, State.BLOCKED), (2, State.BLOCKED), (3, State.AWAITING_APPROVAL), (None, State.AWAITING_APPROVAL)],
)
def test_units_must_hold_both_groups(both, state):
    workflow = decide(DONORS, columns={"donor_id": {"n_units_with_both_groups": both}})
    assert workflow.current is state
    if both is None:
        assert any("is not stated" in text for text in workflow.plan.limitations)


# Missing information and restrictions


@pytest.mark.parametrize(
    "field",
    [
        "objective",
        "perturbation",
        "comparison_population",
        "control_population",
        "cell_type_specific",
        "requested_analysis",
    ],
)
def test_missing_biological_information_is_asked_for(field):
    workflow = decide(DONORS, {field: None})
    assert (workflow.current, workflow.plan) == (State.NEEDS_CLARIFICATION, None)
    assert len(workflow.questions) == 1


@pytest.mark.parametrize(
    "question, dataset, state, expected",
    [
        ({"requested_analysis": "lineage_tracing"}, {}, State.BLOCKED, "not in the capability registry"),
        ({"control_population": "other_cells"}, {}, State.BLOCKED, "not replaced automatically"),
        ({}, {"raw_counts": False}, State.BLOCKED, "needs raw counts"),
        ({}, {"raw_counts": None}, State.NEEDS_CLARIFICATION, "contain raw counts"),
        ({"perturbation": "GENE_X"}, {}, State.NEEDS_CLARIFICATION, "'GENE_X' is not a value"),
    ],
)
def test_unsupported_or_incomplete_requests_get_no_plan(question, dataset, state, expected):
    workflow = decide(DONORS, question, **dataset)
    assert (workflow.current, workflow.plan) == (state, None)
    assert expected in " ".join(workflow.restrictions + workflow.questions)


@pytest.mark.parametrize("state", [Availability.UNSUPPORTED, Availability.NOT_VERIFIED])
def test_a_capability_that_is_not_ready_blocks_the_request(state):
    changed = dataclasses.replace(CAPABILITIES["replicate_pseudobulk"], availability=state)
    workflow = run(*read_request(DONORS), {**CAPABILITIES, changed.id: changed})
    assert workflow.current is State.BLOCKED and state.value in workflow.restrictions[0]


def test_restricted_capability_is_reported():
    workflow = decide(DONORS)
    assert any("available with restrictions" in c.message for v in workflow.validations for c in v.checks)
    assert set(CAPABILITIES["replicate_pseudobulk"].limitations) <= set(workflow.plan.limitations)


# Safety of the components themselves


def test_planner_refuses_an_invalid_request():
    question, dataset = read_request(ONE_DONOR)
    workflow = run(question, dataset)
    modules = modules_for(CAPABILITIES["replicate_pseudobulk"], question, CAPABILITIES)
    with pytest.raises(ValueError, match="missing or failed"):
        build_plan(question, dataset, modules, workflow.validations)


def test_validation_cannot_be_skipped():
    with pytest.raises(ValueError, match="not allowed"):
        WorkflowState().move_to(State.PLAN_READY, "shortcut")


@pytest.mark.parametrize(
    "path, value",
    [
        (("question", "experimental_units"), "donor_id"),
        (("question", "cell_type_specific"), "yes"),
        (("dataset", "columns", "donor_id", "n_unique"), True),
        (("dataset", "columns", "donor_id", "n_missing"), -1),
        (("dataset", "columns", "donor_id", "role"), "patient"),
    ],
)
def test_malformed_requests_are_rejected(path, value, tmp_path, capsys):
    request = copy.deepcopy(DONORS)
    target = request
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(SchemaError):
        read_request(request)
    file = tmp_path / "request.json"
    file.write_text(json.dumps(request))
    assert cli.main(["plan", str(file)]) == 2
    assert "Cannot read the request" in capsys.readouterr().err


def test_command_line_only_plans():
    """In a fresh process: no other program is started, no network used, and the pipeline is not loaded."""
    script = """
import sys
def guard(event, args):
    if event.startswith(("subprocess.", "socket.", "os.system", "os.exec", "os.posix_spawn", "os.fork")):
        raise RuntimeError("forbidden: " + event)
sys.addaudithook(guard)
from perturbseq_agent.cli import main
codes = [main(["plan", path]) for path in sys.argv[1:]]
assert codes == [0] * 4, codes
assert not {"perturbseq_pipeline", "scanpy", "anndata"} & set(sys.modules)
"""
    files = sorted(str(path) for path in (ROOT / "examples").glob("*.json"))
    done = subprocess.run(
        [sys.executable, "-B", "-c", script, *files],
        env={"PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.count('"current": "AWAITING_APPROVAL"') == 2
