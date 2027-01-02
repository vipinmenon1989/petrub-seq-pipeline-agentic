"""Translates a plan into the pipeline's configuration and lets the pipeline check it.

The pipeline is an optional dependency. It is imported only when a preview is
requested, and only its configuration is used: nothing here can start a run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .schemas import AnalysisPlan, ConfigurationPreview, PipelineCheck, RuntimeConfiguration
from .state import WorkflowState

PLAN, RUNTIME, DEFAULT = "plan", "runtime configuration", "pipeline default"


class ConfigurationError(ValueError):
    """Settings that cannot be put into one configuration."""


# --- Translation ----------------------------------------------------------------


def to_nested(settings: Mapping[str, Any]) -> Dict[str, Any]:
    """Turn ``{"replicate.enabled": True}`` into ``{"replicate": {"enabled": True}}``."""
    nested: Dict[str, Any] = {}
    # Shorter keys first, so that a value is always seen before a key below it.
    for key in sorted(settings, key=lambda k: k.count(".")):
        parts = key.split(".")
        if not all(parts):
            raise ConfigurationError(f"{key!r} is not a valid setting name")
        section = nested
        for depth, name in enumerate(parts[:-1], 1):
            if ".".join(parts[:depth]) in settings:
                raise ConfigurationError(f"{'.'.join(parts[:depth])!r} and {key!r} set the same section twice")
            section = section.setdefault(name, {})
        section[parts[-1]] = settings[key]
    return nested


def find_conflicts(plan: Mapping[str, Any], runtime: Mapping[str, Any]) -> List[str]:
    """Runtime settings that contradict the plan. Equal settings are no conflict."""
    conflicts = []
    for key, value in runtime.items():
        # In Python 1 == True, so the types are compared as well.
        if key in plan and (value != plan[key] or type(value) is not type(plan[key])):
            conflicts.append(
                f"{key}: the plan says {plan[key]!r}, the runtime configuration says {value!r}. The plan is not "
                "changed. To change the design, change the request and plan again."
            )
    if plan and "run.stop_after" in runtime:
        conflicts.append("run.stop_after ends the run before the planned analyses.")
    return conflicts


# --- Runtime information ----------------------------------------------------------


def missing_information(runtime: Mapping[str, Any]) -> List[str]:
    """What only the researcher can supply. No path is guessed."""
    missing = []
    if not runtime.get("input.h5ad") and not runtime.get("input.mtx_dirs"):
        missing.append("Input data: set 'input.h5ad' or 'input.mtx_dirs' in 'inputs'.")
    if not runtime.get("run.outdir"):
        missing.append("Output folder: set 'run.outdir' in 'outputs'. The pipeline default is not used silently.")
    return missing


def _notices(plan: AnalysisPlan, runtime: RuntimeConfiguration) -> List[str]:
    """Points that are allowed but that somebody has to confirm."""
    notices, settings = [], {**runtime.all_settings(), **plan.pipeline_settings}
    for key, value in runtime.analysis_settings.items():
        if key not in plan.pipeline_settings:
            notices.append(f"{key} = {value!r} is an analysis setting that the planning step did not review.")
    if settings.get("input.h5ad"):
        if not any(settings.get(f"input.{name}") for name in ("guide_obs_column", "guide_h5ad", "guide_table")):
            notices.append("No source of guide assignments is named. The pipeline will look for guides in the file.")
        if plan.pipeline_settings.get("replicate.enabled") and "input.counts_layer" not in settings:
            notices.append("'input.counts_layer' is not set. Pseudobulk needs raw counts; confirm where they are.")
        if not settings.get("metadata.file") and settings.get("metadata.require_for_multilane") is not False:
            notices.append(
                "If the file has several lanes and no column 'sample_id', the pipeline stops at the start. Then set "
                "'metadata.require_for_multilane' to false in 'inputs', to use the columns of the file. A separate "
                "table ('metadata.file') is possible only without the run controller of this program."
            )
    if settings.get("input.mtx_dirs") and not settings.get("metadata.file"):
        notices.append("Matrix folders hold no sample metadata. Without 'metadata.file', planned columns are absent.")
    return notices


# --- The pipeline -----------------------------------------------------------------


def _load_pipeline() -> Tuple[Any, Any]:
    """Import the configuration modules of the pipeline, or raise ImportError."""
    from perturbseq_pipeline import config, run_manifest

    return config, run_manifest


def _type_errors(supplied: Mapping[str, Any], defaults: Mapping[str, Any], path: str = "") -> List[str]:
    """Settings of another type than their default. The pipeline accepts them without a message."""
    errors = []
    for name, value in supplied.items():
        default = defaults.get(name)
        if isinstance(default, dict) and default:
            if isinstance(value, dict):
                errors += _type_errors(value, default, f"{path}{name}.")
            else:
                errors.append(f"{path}{name} is a section, not a single value: {value!r}")
        elif isinstance(default, (bool, int, float, str)):
            if value is None and not isinstance(default, bool):
                continue  # null switches a limit off
            number = isinstance(default, (int, float)) and not isinstance(default, bool)
            expected = (int, float) if number else type(default)
            if not isinstance(value, expected) or (number and isinstance(value, bool)):
                errors.append(f"{path}{name} should look like {default!r}, got {value!r}")
    return errors


def check_with_pipeline(configuration: Dict[str, Any]) -> PipelineCheck:
    """Ask the pipeline's own ``Config``. It opens no dataset and starts no analysis."""
    try:
        config, run_manifest = _load_pipeline()
    except ImportError as error:
        return PipelineCheck(
            "NOT_CHECKED",
            f"The scientific pipeline cannot be imported ({error}). The configuration is NOT validated. "
            "Planning works without the pipeline; see docs/installation.md for its setup.",
        )
    source = str(Path(config.__file__).parent)
    defaults = config.Config().to_dict()
    unknown = sorted(set(configuration) - set(defaults))
    if unknown:
        return PipelineCheck(
            "FAILED",
            f"This copy of the pipeline does not know the sections {unknown}. Either the names are wrong, or Python "
            "found another version than the one pinned in the README; check PYTHONPATH.",
            source,
        )
    try:
        candidate = config.Config.from_dict(configuration)  # rejects unknown settings
        errors = _type_errors(configuration, defaults)
        if errors:
            raise ValueError("; ".join(errors))
        candidate.validate()
    except (ValueError, TypeError, AttributeError, OSError) as error:
        return PipelineCheck("FAILED", f"{type(error).__name__}: {error}", source)
    optional = {*run_manifest.OPTIONAL_MODULES, "basic_qc"}  # basic_qc runs only with run.stop_after
    return PipelineCheck(
        "PASSED",
        "The pipeline accepts the configuration. This does not show that an analysis will succeed.",
        source,
        candidate.to_dict(),
        tuple(label for name, label in run_manifest.STAGES if name not in optional),
    )


def write_configuration(resolved: Mapping[str, Any], path: Path) -> None:
    """Write all settings as JSON, which is also YAML, and make sure that the pipeline reads the same values."""

    def text(value: Any) -> str:
        if isinstance(value, Mapping):
            return "{" + ", ".join(f"{json.dumps(str(key))}: {text(item)}" for key, item in value.items()) + "}"
        if isinstance(value, (list, tuple)):
            return "[" + ", ".join(text(item) for item in value) + "]"
        written = json.dumps(value)
        # PyYAML reads 1e-05 as a text, but 1.0e-05 as a number.
        return written.replace("e", ".0e", 1) if isinstance(value, float) and re.match(r"-?\d+e", written) else written

    sections = ",\n".join(f"{json.dumps(name)}: {text(section)}" for name, section in resolved.items())
    with open(path, "x", encoding="utf-8") as file:
        file.write("{\n" + sections + "\n}\n")
    config, _ = _load_pipeline()
    if json.dumps(config.Config.from_yaml(path).to_dict()) != json.dumps(resolved):
        raise ConfigurationError("the pipeline reads the written configuration differently")


def _enabled_modules(resolved: Mapping[str, Any], origin: Mapping[str, str]) -> Dict[str, str]:
    """Every module that is switched on, and who switched it on."""
    return {
        name: origin.get(f"{name}.enabled", DEFAULT)
        for name, section in resolved.items()
        if isinstance(section, dict) and section.get("enabled") is True
    }


# --- Preview ------------------------------------------------------------------------


def preview(
    workflow: WorkflowState, runtime: Optional[RuntimeConfiguration] = None
) -> Tuple[ConfigurationPreview, Optional[Dict[str, Any]]]:
    """Return the preview, and all resolved settings if the pipeline accepted them."""
    result = ConfigurationPreview(
        status={
            "biological_request": workflow.current.value,
            "configuration": "NOT_BUILT",
            "pipeline_validation": "NOT_CHECKED",
            "input_files": "NOT_CHECKED",
            "scientific_feasibility": "NOT_ESTABLISHED",
            "execution": "NOT_AUTHORIZED",
        },
        questions=workflow.questions,
        restrictions=workflow.restrictions,
    )
    plan = workflow.plan
    if plan is None:
        result.pipeline_message = "No configuration is built, because the request has no analysis plan."
        return result, None

    runtime = runtime or RuntimeConfiguration()
    settings = runtime.all_settings()
    result.limitations = plan.limitations
    result.notices = _notices(plan, runtime)
    result.missing = missing_information({**settings, **plan.pipeline_settings})
    if plan.input_requirement:
        result.missing[:0] = [plan.input_requirement]
    result.origin = {**dict.fromkeys(settings, RUNTIME), **dict.fromkeys(plan.pipeline_settings, PLAN)}
    result.conflicts = find_conflicts(plan.pipeline_settings, settings)
    if not result.conflicts:
        try:
            result.configuration = to_nested({**settings, **plan.pipeline_settings})
        except ConfigurationError as error:
            result.conflicts = [str(error)]
    if result.conflicts:
        result.status["configuration"] = "CONFLICTING"
        result.pipeline_message = "Not checked, because the settings contradict each other."
        return result, None
    if result.missing:
        result.status["configuration"] = "INCOMPLETE"
        result.pipeline_message = "Not checked, because runtime information is missing."
        return result, None

    result.status["configuration"] = "COMPLETE"
    check = check_with_pipeline(result.configuration)
    result.status["pipeline_validation"] = check.status
    result.pipeline_message, result.pipeline_source = check.message, check.source
    result.stages_always_run = check.stages_always_run
    if check.resolved:
        result.modules = _enabled_modules(check.resolved, result.origin)
        for name, origin in result.modules.items():
            if origin != PLAN:
                result.notices.append(
                    f"The module {name!r} would also run ({origin}), but is not part of the plan. To leave it out, "
                    f"set '{name}.enabled' to false in 'analysis_settings'."
                )
    return result, check.resolved
