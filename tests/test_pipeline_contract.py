"""The registry must describe the pipeline as it is. Reads the pipeline; computes nothing."""

import re
import sys
from pathlib import Path

import pytest

from perturbseq_agent.capabilities import CAPABILITIES

SOURCE = Path(__file__).parents[1] / "workspace" / "perturbseq-pipeline" / "src"
pytestmark = pytest.mark.skipif(not SOURCE.is_dir(), reason="needs the pipeline clone in workspace/")


def test_the_proposed_image_has_every_dependency():
    def names(lines):
        return {re.match(r"[A-Za-z0-9-]+", line)[0].lower() for line in lines if line and not line.startswith("#")}

    project = (SOURCE.parent / "pyproject.toml").read_text(encoding="utf-8")
    needed = re.findall(r'^    "(.+)",$', project.split("\ndependencies = [")[1].split("\n]")[0], re.MULTILINE)
    pinned = (Path(__file__).parents[1] / "containers/requirements.txt").read_text(encoding="utf-8").splitlines()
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

    if capability.min_units:
        section = getattr(config, capability.config_section)
        default = section.min_replicates if capability.config_section == "replicate" else section.min_units
        assert capability.min_units == default
