"""A simulated cluster for tests and demonstrations. NOTHING HERE IS SLURM, APPTAINER OR THE SCIENTIFIC PIPELINE.

It writes small programs with the names sbatch, squeue, sacct, scancel and apptainer into a folder, and a stand-in for
the pipeline that computes nothing. The job script itself is the real one, and it is really started with bash. So the
simulation tests our side: proposal, approval, script, checks inside the job, states and inventory. It does not test a
scheduler, a container or an analysis.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import make_demo_dataset

from perturbseq_agent.execution import Executions
from perturbseq_agent.launch import read_settings

ROOT = Path(__file__).resolve().parents[1]
STUDY = "gene_a"
RESOURCES = {"cpus": 4, "memory_gb": 16, "minutes": 60, "gpus": 0}

PROGRAMS = '''#!{python} -IS
"""SIMULATION of sbatch, squeue, sacct and scancel. The jobs are entries of a JSON file."""
import json, pathlib, sys

file = pathlib.Path(__file__).resolve().parent.parent / "cluster.json"
data = json.loads(file.read_text())
program, arguments = pathlib.Path(sys.argv[0]).name, sys.argv[1:]
data["calls"].append([program, *arguments])
mode = data["mode"]


def leave(code=0, text="", error=""):
    file.write_text(json.dumps(data))
    sys.stdout.write(text)
    sys.stderr.write(error)
    sys.exit(code)


def option(name):
    return arguments[arguments.index(name) + 1] if name in arguments else None


if mode == "down":
    leave(1, error=f"{{program}}: error: Unable to contact slurm controller (connect failure)\\n")
number, name = option("--jobs"), option("--name")
jobs = [job for job in data["jobs"] if number in (None, job["id"]) and name in (None, job["name"])]
if program == "sbatch":
    if mode == "refuse":
        leave(1, error="sbatch: error: Batch job submission failed: Requested node configuration is not available\\n")
    lines = pathlib.Path(arguments[-1]).read_text().splitlines()
    wanted = dict(line[10:].partition("=")[::2] for line in lines if line.startswith("#SBATCH --"))
    number = str(1000 + len(data["jobs"]) + 1)
    if mode != "lost":
        data["jobs"].append(
            dict(id=number, name=wanted["job-name"], state="PENDING", exit="0:0", script=arguments[-1], wanted=wanted)
        )
    if mode in ("unclear", "lost"):
        leave(1, error="sbatch: error: Batch job submission failed: Socket timed out on send/recv operation\\n")
    leave(text=number + "\\n")
if program == "squeue":
    waiting = [j for j in jobs if j["state"] in ("PENDING", "RUNNING")]
    rows = [f"{{j['id']}}|{{j['name']}}|{{j['state']}}|{{j.get('reason', 'None')}}" for j in waiting]
    if option("--jobs") and not rows:
        leave(1, error="slurm_load_jobs error: Invalid job id specified\\n")
    leave(text="".join(row + "\\n" for row in rows))
if program == "sacct":
    text = ""
    for j in [] if mode == "no accounting" else jobs:
        w, times = j["wanted"], "2027-01-01T10:00:00|2027-01-01T10:01:00|2027-01-01T10:21:00|1200|01:00:00"
        rest = f"{{w['cpus-per-task']}}|{{w['mem']}}"
        text += f"{{j['id']}}|{{j['name']}}|{{j['state']}}|{{j['exit']}}|{{times}}||{{rest}}\\n"
        text += f"{{j['id']}}.batch|batch|{{j['state']}}|{{j['exit']}}|{{times}}|{{j.get('memory', '9G')}}|{{rest}}\\n"
    leave(text=text)
for job in data["jobs"]:
    if job["id"] == arguments[-1] and job["name"] == option("--name"):
        job["state"] = "CANCELLED"
leave()
'''

APPTAINER = '''#!{python} -IS
"""SIMULATION of 'apptainer exec'. No isolation: it checks the folders and starts the command here."""
import os, pathlib, sys

arguments, variables, folders = sys.argv[1:], {{}}, []
assert arguments.pop(0) == "exec"
while arguments[0].startswith("--"):
    name = arguments.pop(0)
    if name in ("--bind", "--env", "--pwd"):
        value = arguments.pop(0)
        if name == "--env":
            variables.update([value.split("=", 1)])
        elif name == "--bind":
            source, target, mode = value.split(":")
            folders.append((source, target, mode))
            if not pathlib.Path(source).exists():
                sys.exit(f"FATAL: mount source {{source}} doesn't exist")  # code 1; the real program uses 255
image = pathlib.Path(arguments.pop(0))
assert b"SIF_MAGIC" in image.read_bytes()
assert arguments.pop(0) == "python"  # the name inside the image
variables["TMPDIR"] = next(source for source, target, _ in folders if target == "/tmp")
os.execve({python!r}, [{python!r}, *arguments], {{"PATH": "/usr/bin:/bin", **variables}})
'''

CONFIG = '''"""SIMULATION: accepts every setting and checks nothing."""
import copy
import json

DEFAULTS = {"run": {"name": "run", "outdir": "results", "seed": 0}, "compute": {"n_jobs": 1}}
DEFAULTS.update(input={"h5ad": None, "mtx_dirs": None}, enrichment={"enabled": True}, perturbation={"fdr": 1e-05})
DEFAULTS.update({name: {} for name in ("metadata", "guides", "qc", "cell_type", "replicate", "organoid")})
DEFAULTS["meta_analysis"] = {}


class Config:
    def __init__(self, data=None):
        self._data = data or copy.deepcopy(DEFAULTS)

    @classmethod
    def from_dict(cls, data):
        full = copy.deepcopy(DEFAULTS)
        for name, section in data.items():
            full.setdefault(name, {}).update(section)
        return cls(full)

    @classmethod
    def from_yaml(cls, path):
        with open(path) as file:
            return cls.from_dict(json.load(file))

    def validate(self):
        return []

    def resolved_mode(self):
        return "h5ad"

    def to_dict(self):
        return copy.deepcopy(self._data)
'''
MANIFEST = '''"""SIMULATION: the names of the real stages that the adapter and this stand-in use."""
OPTIONAL_MODULES = ("enrichment", "cell_type", "replicate", "organoid")
STAGES = [(name, name) for name in ("load", "qc", "perturbation", *OPTIONAL_MODULES, "outputs", "report")]
'''
CLI = '''"""SIMULATION: writes the records of a run without any analysis. 'run.name' chooses what goes wrong."""
import json
import pathlib
import sys

from .config import Config
from .run_manifest import OPTIONAL_MODULES, STAGES

if "--help" in sys.argv:
    sys.exit(print("SIMULATED PIPELINE"))
options = dict(zip(sys.argv[2::2], sys.argv[3::2]))
config, out = Config.from_yaml(options["--config"]).to_dict(), pathlib.Path(options["--outdir"])
name = config["run"]["name"]
print("SIMULATED PIPELINE: no analysis is made")
(out / "logs").mkdir()
rows, outputs = [], {}
for stage, label in STAGES:
    enabled = stage not in OPTIONAL_MODULES or config.get(stage, {}).get("enabled", False)
    status, note = ("completed", "") if enabled else ("disabled", "")
    if "incomplete" in name and stage == "replicate" and enabled:
        status, note = "failed", "SIMULATED failure of one analysis"
    rows.append({"module": stage, "label": label, "enabled": enabled, "status": status, "note": note, "seconds": 0.0})
    (out / "logs" / "module_status.json").write_text(json.dumps(rows))
    if "broken" in name and stage == "perturbation":
        sys.exit("SIMULATED error of the pipeline")
    if enabled and status == "completed" and stage in OPTIONAL_MODULES:
        outputs[stage] = str(out / f"{stage}.csv")
        pathlib.Path(outputs[stage]).write_text("SIMULATED\\n")
outputs["report"] = str(out / "report.html")
pathlib.Path(outputs["report"]).write_text("<p>SIMULATED REPORT, no scientific content</p>")
record = {"outputs": outputs, "module_status": rows, "warnings": []}
(out / "logs" / "run_manifest.json").write_text(json.dumps(record))
'''


def _program(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _git(folder: Path, *arguments: str) -> str:
    who = ("-c", "user.name=Simulation", "-c", "user.email=simulation@example.org", "-c", "commit.gpgsign=false")
    command = ["git", "-C", str(folder), *who, "-c", f"core.hooksPath={os.devnull}", *arguments]
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    return subprocess.run(command, check=True, capture_output=True, text=True, env=environment).stdout.strip()


def pipeline_repository(folder: Path) -> str:
    """Write a Git repository with the stand-in for the pipeline. Returns its commit."""
    package = folder / "src" / "perturbseq_pipeline"
    package.mkdir(parents=True)
    for name, text in {"__init__": "", "config": CONFIG, "run_manifest": MANIFEST, "cli": CLI}.items():
        (package / f"{name}.py").write_text(text, encoding="utf-8")

    (folder / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    _git(folder, "init", "--quiet")
    _git(folder, "add", ".")
    _git(folder, "commit", "--quiet", "-m", "Simulated pipeline")
    return _git(folder, "rev-parse", "HEAD")


class SimulatedCluster:
    """Folders, settings and programs of a simulated institution. The caller decides what happens to a job."""

    def __init__(self, folder: Path, pipeline: Optional[Path] = None):
        """``pipeline`` is a repository of an earlier simulation, to save time."""
        self.folder = folder
        for name in ("bin", "data", "images"):
            (folder / name).mkdir(parents=True)
        self._file = folder / "cluster.json"
        self._save({"mode": "normal", "jobs": [], "calls": []})
        for name in ("sbatch", "squeue", "sacct", "scancel"):
            _program(folder / "bin" / name, PROGRAMS.format(python=sys.executable))
        _program(folder / "bin" / "apptainer", APPTAINER.format(python=sys.executable))
        self.image = folder / "images" / "simulated.sif"
        self.image.write_bytes(b"#!/usr/bin/env run-singularity\n\0SIF_MAGIC\0SIMULATED, this is no container")
        self.dataset = make_demo_dataset.write(folder / "data" / "screen.h5ad")
        if pipeline is None:
            commit = pipeline_repository(folder / "pipeline")
        else:
            shutil.copytree(pipeline, folder / "pipeline")
            commit = _git(folder / "pipeline", "rev-parse", "HEAD")
        self.settings_file = folder / "execution.json"
        self.settings = {
            "folders": {
                "data": [str(folder / "data")],
                "studies": str(folder / "studies"),
                "runs": str(folder / "runs"),
                "outputs": [str(folder / "outputs")],
            },
            "pipeline": {"folder": str(folder / "pipeline"), "commit": commit},
            "environment": {
                "kind": "apptainer",
                "image": str(self.image),
                "apptainer": str(folder / "bin" / "apptainer"),
            },
            "limits": {"cpus": 32, "memory_gb": 200, "minutes": 1440, "gpus": 1},
            "slurm": {"commands": str(folder / "bin"), "partition": "simulated", "account": "nobody"},
        }
        self.write_settings()

    def _save(self, data: Dict[str, Any]) -> None:
        self._file.write_text(json.dumps(data), encoding="utf-8")

    @property
    def data(self) -> Dict[str, Any]:
        return json.loads(self._file.read_text(encoding="utf-8"))

    def write_settings(self) -> None:
        self.settings_file.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")

    def use_pipeline(self) -> None:
        """Let this process import the stand-in, as PYTHONPATH does for a new process."""
        for name in [name for name in sys.modules if name.split(".")[0] == "perturbseq_pipeline"]:
            del sys.modules[name]
        sys.path.insert(0, str(self.folder / "pipeline" / "src"))
        importlib.invalidate_caches()

    def executions(self) -> Executions:
        """The real controller, with the settings of this simulation."""
        return Executions(read_settings(self.settings_file))

    def mode(self, mode: str) -> None:
        """normal, refuse, unclear (job accepted, answer lost), lost (no job, answer lost), no accounting, down."""
        self._save({**self.data, "mode": mode})

    def calls(self, program: str) -> int:
        return sum(call[0] == program for call in self.data["calls"])

    def _change(self, **values: Any) -> Dict[str, Any]:
        data = self.data
        data["jobs"][-1].update(values)
        self._save(data)
        return data["jobs"][-1]

    def start(self) -> None:
        """The newest job gets a place on the cluster."""
        self._change(state="RUNNING")

    def finish(self, state: Optional[str] = None, exit_code: str = "0:0", memory: str = "9G") -> None:
        """Run the script of the newest job. With ``state``, the cluster stops the job before it does anything."""
        if state:
            self._change(state=state, exit=exit_code, memory=memory)
            return
        job = self.data["jobs"][-1]
        wanted = job["wanted"]
        with open(wanted["output"], "w") as output, open(wanted["error"], "w") as error:
            bash = shutil.which("bash") or "/bin/bash"
            environment = {"PATH": "/usr/bin:/bin", "SLURM_JOB_ID": job["id"], "SLURM_JOB_NAME": job["name"]}
            code = subprocess.run(
                [bash, job["script"]], cwd=wanted["chdir"], env=environment, stdout=output, stderr=error
            ).returncode
        self._change(state="FAILED" if code else "COMPLETED", exit=f"{code}:0", memory=memory)


def confirm_study(runs: Executions, study: str = STUDY) -> None:
    """Record the study of a written conversation. Here the program plays the researcher."""
    path = ROOT / "evals" / "conversations" / "changed_decision.json"
    first, columns = (step["turn"] for step in json.loads(path.read_text(encoding="utf-8"))["steps"][:2])
    space = runs.workspace
    space.propose_interpretation(study, first["question"], fields=first["fields"])
    space.propose_interpretation(study, fields=columns["fields"], dataset="screen.h5ad")
    space.apply_answer(study, space.confirmation_form(study), True, "")


def runtime(name: str) -> Dict[str, Any]:
    return {
        "inputs": {"input.h5ad": "screen.h5ad"},
        "outputs": {"run.name": name, "run.outdir": name},
        "resources": {"compute.n_jobs": 4},
    }


def approve(runs: Executions, run: str) -> None:
    """Here the program plays the researcher. In reality, a person types these words in a terminal."""
    runs.approve(run, runs.phrase("approve", runs.show(run)), "SIMULATION")
