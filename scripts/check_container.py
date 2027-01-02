"""Smoke test of an Apptainer image, with the mounts and options of a real job. It starts no analysis.

    python scripts/check_container.py SETTINGS

SETTINGS are your execution settings, see docs/execution.md. The test imports the packages, which can take a minute. It
writes into a temporary folder inside the 'runs' folder of the settings, and removes it at the end. If it passes, the
image can be used. This does not show that an analysis succeeds, or that its results are right.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List

IMPORTS = ("anndata", "gseapy", "h5py", "igraph", "leidenalg", "scanpy", "skimage", "statsmodels")
VARIABLE = "SMOKE_TEST_OF_THE_CALLER"
#: The smallest configuration that the pipeline accepts. It is only checked; no file is read.
CONFIGURATION = {"run": {"name": "smoke_test"}, "input": {"h5ad": "input.h5ad"}}


# --- Inside the container: only the standard library, and nothing of this repository ---------------------------


def _refused(path: Path, flags: int) -> str:
    """Opening the file for writing must fail. Nothing is written if it does not."""
    try:
        os.close(os.open(path, flags))
    except OSError as error:
        return f"cannot be changed ({error.strerror})"
    raise AssertionError(f"{path} can be changed from inside the container")


def inside(facts: Dict[str, Any]) -> None:
    """Print the result of every check as one line of JSON."""
    import importlib
    from importlib.metadata import distributions

    def python() -> str:
        if sys.version_info[:2] != (3, 11):
            raise AssertionError(f"the packages are made for Python 3.11, found {platform.python_version()}")
        return platform.python_version()

    def packages() -> str:
        found = {d.metadata["Name"].replace("_", "-").replace(".", "-").lower(): d.version for d in distributions()}
        other = {name: found.get(name) for name, version in facts["packages"].items() if found.get(name) != version}
        if other:
            raise AssertionError(f"not as in requirements.lock: {other}")
        return f"{len(facts['packages'])} packages as in requirements.lock"

    def imports() -> str:
        for name in IMPORTS:
            importlib.import_module(name)
        return ", ".join(IMPORTS)

    def pipeline() -> str:
        module = importlib.import_module("perturbseq_pipeline")
        if not Path(module.__file__).is_relative_to(facts["source"]):
            raise AssertionError(f"imported from {module.__file__}, not from the mounted source")
        return "imported from the mounted source"

    def command_line() -> str:
        command = [sys.executable, "-m", "perturbseq_pipeline.cli", "run", "--help"]
        subprocess.run(command, check=True, capture_output=True, timeout=300)
        return "perturbseq_pipeline.cli answers"

    def configuration() -> str:
        config = importlib.import_module("perturbseq_pipeline.config").Config.from_yaml(facts["configuration"])
        config.validate()
        return "read and accepted"

    def output() -> str:
        for folder in (*facts["writable"], tempfile.gettempdir()):
            file = Path(folder) / "smoke_test.txt"
            file.write_text("written inside the container", encoding="utf-8")
            file.unlink()
        return "output, log and temporary folder can be written"

    def isolation() -> str:
        if VARIABLE in os.environ:
            raise AssertionError("variables of the calling shell are visible")
        if Path(facts["not_mounted"]).exists():
            raise AssertionError("a folder that was not mounted is visible")
        return "no variables of the shell, no other folders"

    new_file = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    checks: Dict[str, Callable[[], str]] = {
        "python": python,
        "packages": packages,
        "imports": imports,
        "pipeline": pipeline,
        "command_line": command_line,
        "configuration": configuration,
        "input_read_only": lambda: _refused(Path(facts["input"]), os.O_WRONLY),
        "job_read_only": lambda: _refused(Path(facts["source"]) / "smoke_test.txt", new_file),
        "output": output,
        "isolation": isolation,
    }
    for name, check in checks.items():
        try:
            passed, detail = True, check()
        except Exception as error:  # every check reports, also after another one has failed
            passed, detail = False, f"{type(error).__name__}: {error}"
        print(json.dumps({"check": name, "passed": passed, "detail": detail}), flush=True)


# --- Outside --------------------------------------------------------------------------------------------------


def smoke_test(settings_file: Path) -> List[Dict[str, Any]]:
    """Start the image as a job does, and return the results of all checks."""
    from lock_container import LOCK, versions

    from perturbseq_agent.execution import write_source
    from perturbseq_agent.launch import APPTAINER, JobFolder, container_command, environment_identity, read_settings
    from perturbseq_agent.schemas import SchemaError

    settings = read_settings(settings_file)
    if settings.environment.kind != APPTAINER:
        raise SchemaError("the settings select a Python of the computer, not an image")
    environment = environment_identity(settings.environment)
    print(f"Image: {environment['image']['size_bytes']:,} bytes, sha256 {environment['image']['sha256']}")
    settings.runs_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="smoke-test-", dir=settings.runs_dir) as temporary:
        folder, output, other = JobFolder(Path(temporary)), Path(temporary) / "output", Path(temporary) / "other"
        for new in (folder.job, folder.log, folder.temporary, folder.source, output, other):
            new.mkdir()
        write_source(settings.pipeline_dir, settings.pipeline_commit, folder.source)
        data = Path(temporary) / "input.h5ad"
        data.write_text("only a name for the mount, never read as a dataset", encoding="utf-8")
        folder.config.write_text(json.dumps(CONFIGURATION), encoding="utf-8")
        shutil.copyfile(__file__, folder.runner)
        facts = {
            "packages": versions(LOCK.read_text(encoding="utf-8")),
            "source": str(folder.source / "src"),
            "configuration": str(folder.config),
            "input": str(data),
            "writable": [str(output), str(folder.log)],
            "not_mounted": str(other),
        }
        folder.description.write_text(json.dumps(facts), encoding="utf-8")
        proposal = {"environment": environment, "input": {"path": str(data)}, "resources": {"cpus": 1, "gpus": 0}}
        command = container_command(proposal, folder, output)
        command += [str(settings.environment.image), environment["python"], str(folder.runner)]
        result = subprocess.run(
            [*command, "--inside", str(folder.description)],
            env={"PATH": "/usr/bin:/bin", VARIABLE: "1"},
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
    found = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"check"')]
    started = {"check": "container", "passed": bool(found) and result.returncode == 0, "detail": "started and ended"}
    if not started["passed"]:
        started["detail"] = f"exit code {result.returncode}: {result.stderr.strip()[-1500:]}"
    return [started, *found]


def main(settings_file: Path) -> int:
    try:
        results = smoke_test(settings_file)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"The image cannot be tested: {error}", file=sys.stderr)
        return 2
    for result in results:
        print(f"{'PASSED' if result['passed'] else 'FAILED'}  {result['check']:<16} {result['detail']}")
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        inside(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
    elif len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    else:
        sys.exit(main(Path(sys.argv[1])))
