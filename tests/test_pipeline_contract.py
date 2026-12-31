"""The registry must describe the pipeline as it is. Reads the pipeline; computes nothing."""

import re
import sys
from pathlib import Path

import pytest

from perturbseq_agent.capabilities import CAPABILITIES

SOURCE = Path(__file__).parents[1] / "workspace" / "perturbseq-pipeline" / "src"
pytestmark = pytest.mark.skipif(not SOURCE.is_dir(), reason="needs the pipeline clone in workspace/")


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
