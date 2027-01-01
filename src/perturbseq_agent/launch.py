"""Where and how an approved execution runs: settings of the institution, limits, and the job script.

The settings file belongs to the researcher. An assistant can neither choose nor change it.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .job_runner import FULL, file_identity
from .schemas import SchemaError

APPTAINER, PYTHON = "apptainer", "python"
#: Paths go into a job script and into --bind, where ':' and ',' have a meaning. So only plain paths are accepted.
PLAIN_PATH = re.compile(r"/[A-Za-z0-9_./+@=-]+")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
COMMIT = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Resources:
    """What one job asks for. Every value is stated by somebody; there is no default except 'no GPU'."""

    cpus: int
    memory_gb: int
    minutes: int
    gpus: int = 0


@dataclass(frozen=True)
class Environment:
    """A selected SIF image, or for development an existing Python. One never replaces the other."""

    kind: str
    python: str = "python"
    image: Optional[Path] = None
    apptainer: Optional[Path] = None


@dataclass(frozen=True)
class Settings:
    data_dirs: Tuple[Path, ...]
    studies_dir: Path
    runs_dir: Path
    output_dirs: Tuple[Path, ...]
    pipeline_dir: Path
    pipeline_commit: str
    environment: Environment
    limits: Resources
    slurm_commands: Optional[Path] = None
    partition: Optional[str] = None
    account: Optional[str] = None
    qos: Optional[str] = None


def plain_path(value: Any, name: str) -> Path:
    if not isinstance(value, (str, Path)) or not PLAIN_PATH.fullmatch(str(value)):
        raise SchemaError(
            f"{name}: give an absolute path of letters, digits and _ . / + @ = - only, got {str(value)!r}"
        )
    return Path(value)


def read_resources(data: Any, limits: Optional[Resources] = None) -> Resources:
    """Check a request for resources, and compare it with the limits of the settings file."""
    names = [field.name for field in fields(Resources)]
    if not isinstance(data, Mapping) or set(data) - set(names) or not {"cpus", "memory_gb", "minutes"} <= set(data):
        raise SchemaError("resources need whole numbers for 'cpus', 'memory_gb' and 'minutes', and can have 'gpus'")
    for name, value in data.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < (0 if name == "gpus" else 1):
            raise SchemaError(f"resources: {name} must be a positive whole number, got {value!r}")
        if limits and value > getattr(limits, name):
            raise SchemaError(
                f"resources: {name} = {value} is more than the limit {getattr(limits, name)} in the settings"
            )
    return Resources(**data)


def read_settings(path: Path) -> Settings:
    """Read the settings file. Unknown names are refused, so that a typing error cannot switch off a limit."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    groups = {
        "folders": {"data", "studies", "runs", "outputs"},
        "pipeline": {"folder", "commit"},
        "environment": {"kind", "image", "apptainer", "python"},
        "limits": {"cpus", "memory_gb", "minutes", "gpus"},
        "slurm": {"commands", "partition", "account", "qos"},
    }
    if not isinstance(data, dict) or set(data) - set(groups) or not set(groups) - {"slurm"} <= set(data):
        raise SchemaError(f"the execution settings need the groups {sorted(groups)}; only 'slurm' can be left out")
    for group, names in groups.items():
        if not isinstance(data.get(group, {}), dict) or set(data.get(group, {})) - names:
            raise SchemaError(f"execution settings: '{group}' can have {sorted(names)}")
    folders, pipeline, slurm = data["folders"], data["pipeline"], data.get("slurm", {})
    if set(folders) != groups["folders"] or not all(isinstance(folders[n], list) for n in ("data", "outputs")):
        raise SchemaError("execution settings: 'folders' needs 'data' and 'outputs' as lists, and 'studies' and 'runs'")
    if not COMMIT.fullmatch(str(pipeline.get("commit"))):
        raise SchemaError("execution settings: 'pipeline.commit' must be a complete commit of 40 characters")
    for name in ("partition", "account", "qos"):
        if slurm.get(name) is not None and not NAME.fullmatch(str(slurm[name])):
            raise SchemaError(f"execution settings: 'slurm.{name}' is not a name")
    return Settings(
        data_dirs=tuple(plain_path(folder, "folders.data") for folder in folders["data"]),
        studies_dir=plain_path(folders["studies"], "folders.studies"),
        runs_dir=plain_path(folders["runs"], "folders.runs"),
        output_dirs=tuple(plain_path(folder, "folders.outputs") for folder in folders["outputs"]),
        pipeline_dir=plain_path(pipeline.get("folder"), "pipeline.folder"),
        pipeline_commit=pipeline["commit"],
        environment=_environment(data["environment"]),
        limits=read_resources(data["limits"]),
        slurm_commands=plain_path(slurm["commands"], "slurm.commands") if slurm.get("commands") else None,
        **{name: slurm.get(name) for name in ("partition", "account", "qos")},
    )


def _environment(data: Mapping[str, Any]) -> Environment:
    if data.get("kind") == APPTAINER:
        python = str(data.get("python", "python"))  # a name or a path inside the image
        if not NAME.fullmatch(python):
            plain_path(python, "environment.python")
        image, program = (plain_path(data.get(name), f"environment.{name}") for name in ("image", "apptainer"))
        return Environment(APPTAINER, python, image, program)
    if data.get("kind") == PYTHON and not {"image", "apptainer"} & set(data):
        return Environment(PYTHON, str(plain_path(data.get("python"), "environment.python")))
    raise SchemaError("execution settings: 'environment.kind' is 'apptainer', with 'image', or 'python', without it")


# --- Identity of the environment --------------------------------------------------------------

LIST_PACKAGES = (
    "import hashlib, importlib.metadata as m, platform\n"
    "names = sorted({f'{d.metadata[\"Name\"]}=={d.version}' for d in m.distributions()})\n"
    "print(platform.python_version(), len(names), hashlib.sha256('\\n'.join(names).encode()).hexdigest())"
)


def environment_identity(environment: Environment) -> Dict[str, Any]:
    """What identifies the software of a run. The image is read completely, because it holds all of it."""
    if environment.kind == APPTAINER:
        with open(environment.image, "rb") as file:
            if b"SIF_MAGIC" not in file.read(64):
                raise SchemaError(f"{environment.image.name} is not an Apptainer image in SIF format")
        image = file_identity(environment.image, FULL)
        return {
            "kind": APPTAINER,
            "image": {name: image[name] for name in ("path", "size_bytes", "method", "sha256")},
            "apptainer": str(environment.apptainer),
            "python": environment.python,
        }
    result = subprocess.run(
        [environment.python, "-I", "-c", LIST_PACKAGES], capture_output=True, text=True, timeout=60, check=False
    )
    answer = result.stdout.split()
    if result.returncode or len(answer) != 3:
        raise SchemaError("the Python of the execution settings cannot be started")
    return {
        "kind": PYTHON,
        "python": environment.python,
        "python_version": answer[0],
        "packages": int(answer[1]),
        "packages_sha256": answer[2],
    }


# --- Job script -----------------------------------------------------------------------------


@dataclass(frozen=True)
class JobFolder:
    """The files of one attempt. ``job`` is never written by the job."""

    root: Path

    job = property(lambda self: self.root / "job")
    log = property(lambda self: self.root / "log")
    temporary = property(lambda self: self.root / "tmp")
    source = property(lambda self: self.root / "job" / "pipeline")
    config = property(lambda self: self.root / "job" / "config.yaml")
    runner = property(lambda self: self.root / "job" / "job_runner.py")
    description = property(lambda self: self.root / "job" / "job.json")
    script = property(lambda self: self.root / "job" / "job.sbatch")


def _variables(proposal: Mapping[str, Any], folder: JobFolder, temporary: str) -> Dict[str, str]:
    """The complete environment of the pipeline. Nothing of the login shell gets in."""
    cpus = str(proposal["resources"]["cpus"])
    return {
        "PYTHONPATH": str(folder.source / "src"),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "OMP_NUM_THREADS": cpus,
        "OPENBLAS_NUM_THREADS": cpus,
        "SLURM_CPUS_PER_TASK": cpus,
        "MPLBACKEND": "Agg",
        "TMPDIR": temporary,
        "MPLCONFIGDIR": temporary,
        "NUMBA_CACHE_DIR": temporary,
        "XDG_CACHE_HOME": temporary,
        "LC_ALL": "C.UTF-8",
        "GIT_DIR": "/dev/null",  # otherwise the pipeline could record the commit of a repository around the run folder
    }


def container_command(proposal: Mapping[str, Any], folder: JobFolder, output: Path) -> List[str]:
    """Apptainer with exactly the folders that the run needs, at the same paths as outside."""
    environment, source = proposal["environment"], proposal["input"]["path"]
    command = [environment["apptainer"], "exec", "--containall", "--no-home", "--cleanenv"]
    command += ["--nv"] if proposal["resources"]["gpus"] else []
    for path, target, mode in (
        (source, source, "ro"),
        (folder.job, folder.job, "ro"),
        (folder.log, folder.log, "rw"),
        (output, output, "rw"),
        (folder.temporary, "/tmp", "rw"),  # the default in a container is very small
    ):
        command += ["--bind", f"{path}:{target}:{mode}"]
    command += ["--pwd", str(output)]
    for name, value in _variables(proposal, folder, "/tmp").items():
        command += ["--env", f"{name}={value}"]
    return command


def job_script(proposal: Mapping[str, Any], folder: JobFolder, output: Path, name: str) -> str:
    """The complete script for sbatch. Every value was checked before, and is quoted again."""
    resources, environment, scheduler = proposal["resources"], proposal["environment"], proposal["scheduler"]
    hours, minutes = divmod(resources["minutes"], 60)
    options = {
        "job-name": name,
        "nodes": 1,
        "ntasks": 1,
        "cpus-per-task": resources["cpus"],
        "mem": f"{resources['memory_gb']}G",
        "time": f"{hours:02d}:{minutes:02d}:00",
        "gres": f"gpu:{resources['gpus']}" if resources["gpus"] else None,
        "partition": scheduler["partition"],
        "account": scheduler["account"],
        "qos": scheduler["qos"],
        "chdir": folder.log,
        "output": folder.log / "slurm.out",
        "error": folder.log / "slurm.err",
        "export": "NONE",
    }
    lines = ["#!/bin/bash", *(f"#SBATCH --{key}={value}" for key, value in options.items() if value is not None)]
    lines += ["#SBATCH --no-requeue", "", "# Written by perturbseq-agent for one approved attempt. Do not change it."]
    lines += ["set -eu", "umask 077", ""]

    start = ["/usr/bin/env", "-i", "PATH=/usr/bin:/bin"]
    passed = {name: f'{name}="${{{name}:-}}"' for name in ("SLURM_JOB_ID", "SLURM_JOB_NAME", "CUDA_VISIBLE_DEVICES")}
    if environment["kind"] == APPTAINER:
        image = shlex.quote(environment["image"]["path"])
        program = shlex.quote(environment["apptainer"])
        check = shlex.quote(f"{environment['image']['sha256']}  {environment['image']['path']}")
        lines += [
            f"test -x {program} || exit 87",
            f"test -r {image} || exit 83",
            f"test -r {shlex.quote(proposal['input']['path'])} || exit 80",  # Apptainer would only report a mount error
            f"echo {check} | sha256sum --check --status || exit 84",
        ]
        command = _quoted([*start, *container_command(proposal, folder, output)])
        command += "".join(f" --env {text}" for text in passed.values())
        command += f" {image}"
    else:
        variables = _variables(proposal, folder, str(folder.temporary))
        command = _quoted([*start, *(f"{key}={value}" for key, value in variables.items())])
        command += "".join(f" {text}" for text in passed.values())
        command += f" {shlex.quote('HOME=' + str(folder.temporary))}"
    lines.append(f"exec {command} {_quoted([environment['python'], folder.runner, folder.description])}")
    return "\n".join(lines) + "\n"


def _quoted(parts: Sequence[Any]) -> str:
    return " ".join(shlex.quote(str(part)) for part in parts)


def job_description(proposal: Mapping[str, Any], folder: JobFolder, output: Path) -> Dict[str, Any]:
    """What job_runner.py compares and starts."""
    return {
        "input": proposal["input"],
        "configuration": file_identity(folder.config),
        "output": str(output),
        "log": str(folder.log),
        "arguments": ["-m", "perturbseq_pipeline.cli", "run", "--config", str(folder.config), "--outdir", str(output)],
    }
