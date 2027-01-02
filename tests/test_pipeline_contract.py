"""The registry must describe the pipeline as it is. Reads the pipeline; computes nothing."""

import json
import re
import sys
from pathlib import Path

import check_container
import pytest

from perturbseq_agent import capabilities
from perturbseq_agent.capabilities import CAPABILITIES
from perturbseq_agent.orchestrator import run
from perturbseq_agent.pipeline_adapter import preview
from perturbseq_agent.schemas import read_request, read_runtime

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "workspace" / "perturbseq-pipeline" / "src"
FILES = ("01_donor_replicates.json", "runtime/demo.json")
pytestmark = pytest.mark.skipif(not SOURCE.is_dir(), reason="needs the pipeline clone in workspace/")


def test_the_proposed_image_has_every_dependency():
    def names(lines):
        return {re.match(r"[A-Za-z0-9-]+", line)[0].lower() for line in lines if line and not line.startswith("#")}

    project = (SOURCE.parent / "pyproject.toml").read_text(encoding="utf-8")
    needed = re.findall(r'^    "(.+)",$', project.split("\ndependencies = [")[1].split("\n]")[0], re.MULTILINE)
    pinned = (ROOT / "containers/requirements.txt").read_text(encoding="utf-8").splitlines()
    assert needed and names(needed) == names(pinned)


@pytest.fixture(scope="module")
def pipeline_config():
    sys.path.insert(0, str(SOURCE))
    try:
        from perturbseq_pipeline import config
    finally:
        sys.path.remove(str(SOURCE))
    assert Path(config.__file__).is_relative_to(SOURCE), f"wrong pipeline copy: {config.__file__}"
    return config.Config


def test_the_pipeline_accepts_the_configuration_of_the_smoke_test(pipeline_config, tmp_path):
    """The simulated pipeline accepts everything, so only the real one can show this."""
    file = tmp_path / "config.yaml"
    file.write_text(json.dumps(check_container.CONFIGURATION), encoding="utf-8")
    pipeline_config.from_yaml(file).validate()


@pytest.mark.parametrize("capability", CAPABILITIES.values(), ids=CAPABILITIES)
def test_registry_matches_the_pipeline(capability, pipeline_config):
    module, function = capability.entry_point.split(":")
    source = (SOURCE / Path(*module.split("."))).with_suffix(".py").read_text()
    assert re.search(rf"^def {function}\(", source, re.MULTILINE)

    nested = {}
    for key, value in capability.settings.items():
        *parents, last = key.split(".")
        assert parents[0] == capability.config_section
        section = nested
        for name in parents:
            section = section.setdefault(name, {})
        section[last] = value
    config = pipeline_config.from_dict(nested)  # rejects unknown keys

    section = getattr(config, capability.config_section)
    own = {f"{capability.config_section}.{name}" for name in ("control", "primary_control") if hasattr(section, name)}
    translated = {"cell_type.control"}  # the planner sets it from the question
    assert own - translated <= set(capability.settings), "otherwise the pipeline uses its own control"

    if capability.min_units:
        default = section.min_replicates if capability.config_section == "replicate" else section.min_units
        assert capability.min_units == default


def test_the_documented_entry_is_enough_for_another_stage(pipeline_config, monkeypatch):
    """The example of docs/extending-the-workflow.md, in memory only. Nothing else in the code knows this analysis."""
    guide = (ROOT / "docs/extending-the-workflow.md").read_text(encoding="utf-8")
    entry = eval(guide.split("```python\n")[1].split("```")[0], vars(capabilities).copy())
    assert entry.id not in CAPABILITIES
    monkeypatch.setitem(CAPABILITIES, entry.id, entry)
    monkeypatch.syspath_prepend(str(SOURCE))
    test_registry_matches_the_pipeline(entry, pipeline_config)

    request, runtime = (json.loads((ROOT / "examples" / name).read_text()) for name in FILES)
    request["question"]["requested_analysis"] = entry.id
    result, resolved = preview(run(*read_request(request)), read_runtime(runtime))
    assert result.status["pipeline_validation"] == "PASSED"
    assert request["question"]["control_population"] == "non_targeting"
    assert resolved["enrichment"]["primary_control"] == "ntc"
    assert result.modules["enrichment"] == "plan" and "cell_type" not in result.modules
