"""All quality checks. Run this before a push; the CI workflow calls the same checks.

    python scripts/check_quality.py                     everything, with and without the pipeline
    python scripts/check_quality.py --mode standalone   without the scientific pipeline
    python scripts/check_quality.py --only hygiene      one check
    python scripts/check_quality.py --commit HEAD       a commit instead of the working files

Exit code 0: no check failed. Exit code 1: at least one failed. A check whose tool is missing is
reported as NOT RUN, never as passed. With --only, --commit or --pre-push, it fails.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import venv
import xml.etree.ElementTree as ElementTree
import zipfile
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional, Tuple

HOME = Path(__file__).resolve().parents[1]  # the repository of this script, with the optional .venv
ROOT = HOME  # what is checked: HOME, or a temporary copy of a commit
PIPELINE = HOME / "workspace" / "perturbseq-pipeline"
PIPELINE_COMMIT = "f276c2ad6b6132391b72dc208b053c4e28820a7f"  # also in ci.yml and the guides; a test compares them
MCP_TESTS = "tests/test_mcp_server.py"  # the check 'mcp' runs them, with a Python that has the MCP SDK
PIPELINE_SKIP = "needs the pipeline clone in workspace/"  # the only accepted reason for a skipped test

MAX_BYTES = 100_000
ALLOWED_IGNORED_FILES: Tuple[str, ...] = ()  # small demonstration files, added on purpose with "git add -f"
SENSITIVE_NAMES = re.compile(
    r"^evals/records/|(^|/)(CLAUDE\.local\.md|settings\.local\.json|\.env(\.(?!example$).*)?|\.netrc|credentials\.json"
    r"|id_(rsa|ed25519)[^/]*|[^/]+\.(pem|key))$"
)
SENSITIVE_TEXT = {
    "personal or cluster path": re.compile(r"/(?:home|Users|autofs|local/projects|gpfs|lustre)[\w.-]*/\w"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY"),
    "access token": re.compile(
        r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_\w{30,}|github_pat_\w{30,}|glpat-[\w-]{20,}|sk-[\w-]{20,}|hf_\w{30,}"
        r"|xox[abprs]-[\w-]{10,})"
    ),
    "assigned secret": re.compile(
        r"(?i)\b\w*(?:password|passwd|secret|token|api_?key)\w*[\"']?\s*[:=]\s*[\"'][^\"'\s]{12,}[\"']"
    ),
}


PYTHONS = ("bin/python", "Scripts/python.exe")


class NotRun(Exception):
    """A required tool is missing."""


class Result(NamedTuple):
    problems: List[str]
    summary: str = ""


# Git passes its own variables to hooks. They would redirect commands for the pipeline clone to this repository.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
CLEAN_ENV.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")


def run(*command: object, cwd: Optional[Path] = None, **extra_env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd or ROOT,
        env={**CLEAN_ENV, **extra_env},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )


def git(*arguments: str, cwd: Optional[Path] = None) -> str:
    result = run("git", *arguments, cwd=cwd)
    if result.returncode:
        raise RuntimeError(f"git {arguments[0]} failed: {result.stdout.strip()}")
    return result.stdout


def project_files() -> List[str]:
    """Tracked files and new files that Git does not ignore. Ignored workspace content is left out."""
    names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return sorted({name for name in names if name and (ROOT / name).is_file()})


def copy_project(target: Path) -> Path:
    """Copy what a fresh clone would contain: no pipeline, no ignored files."""
    for name in project_files():
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target / name)
    return target


def tool(module: str) -> str:
    """A Python that has the tool: the current one, or one of the optional environments .venv and .venv-mcp."""
    if find_spec(module):
        return sys.executable
    for python in (HOME / name / place for name in (".venv", ".venv-mcp") for place in PYTHONS):
        if python.exists() and run(python, "-c", f"import {module}").returncode == 0:
            return str(python)
    raise NotRun(f"'{module}' is not installed here (see CONTRIBUTING.md)")


def snapshot(commit: str, target: Path, source: Path = HOME) -> None:
    """Check out one commit in a temporary clone. The repository itself is not touched."""
    git("clone", "--quiet", "--shared", "--no-checkout", str(source), str(target), cwd=target.parent)
    git("checkout", "--quiet", "--detach", commit, cwd=target)
    # In the clone, origin/main is the local main. Hygiene must compare with the published one.
    published = run("git", "rev-parse", "--verify", "--quiet", "origin/main", cwd=source)
    if published.returncode:
        git("remote", "remove", "origin", cwd=target)
    else:
        git("update-ref", "refs/remotes/origin/main", published.stdout.strip(), cwd=target)
    pipeline = source / "workspace" / "perturbseq-pipeline"
    if pipeline.exists():
        (target / "workspace").mkdir()
        (target / "workspace" / "perturbseq-pipeline").symlink_to(pipeline, target_is_directory=True)


def pushed_commits(lines: Iterable[str]) -> Dict[str, str]:
    """Git gives a pre-push hook one line per branch: local name, local commit, remote name, remote commit."""
    rows = [line.split() for line in lines if line.strip()]
    return {commit: remote for _, commit, remote, _ in rows if set(commit) != {"0"}}  # zeros: branch is deleted


# --- Checks -----------------------------------------------------------------------


def check_syntax() -> Result:
    names = [name for name in project_files() if name.endswith(".py")]
    problems = []
    for name in names:
        try:
            compile((ROOT / name).read_text(encoding="utf-8"), name, "exec")
        except SyntaxError as error:
            problems.append(f"{name}:{error.lineno}: {error.msg}")
    return Result(problems, f"{len(names)} files")


def check_lint() -> Result:
    python = tool("ruff")
    folders = [folder for folder in ("src", "tests", "scripts") if (ROOT / folder).is_dir()]
    # A commit from before the Ruff settings is checked with the current ones.
    own = "[tool.ruff]" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    options = ["--no-cache", "--config", (ROOT if own else HOME) / "pyproject.toml", *folders]
    commands = (("check",), ("format", "--check", "--diff"))
    results = [run(python, "-m", "ruff", *command, *options) for command in commands]
    return Result([r.stdout.strip() for r in results if r.returncode], "ruff check, ruff format")


def scan_name(name: str, size: int) -> List[str]:
    problems = [f"{name}: {size:,} bytes, the limit is {MAX_BYTES:,}"] if size > MAX_BYTES else []
    return problems + ([f"{name}: private or credential file"] if SENSITIVE_NAMES.search(name) else [])


def scan_text(name: str, text: str) -> List[str]:
    """Report place and kind only. The value must not appear in a log."""
    return [
        f"{name}:{number}: {kind}"
        for number, line in enumerate(text.splitlines(), 1)
        for kind, pattern in SENSITIVE_TEXT.items()
        if pattern.search(line)
    ]


def check_hygiene() -> Result:
    """Current files, and every file version in the commits that origin/main does not have yet."""
    problems: List[str] = []
    names = project_files()
    for name in names:
        data = (ROOT / name).read_bytes()
        problems += scan_name(name, len(data)) + scan_text(name, data.decode("utf-8", "replace"))

    ignored = git("ls-files", "-z", "--cached", "--ignored", "--exclude-standard").split("\0")
    problems += [f"{n}: tracked, but .gitignore excludes it" for n in ignored if n and n not in ALLOWED_IGNORED_FILES]

    if run("git", "rev-parse", "--verify", "--quiet", "origin/main").returncode:
        return Result([*problems, "origin/main is unknown, so new commits cannot be checked: git fetch origin main"])
    log = git("log", "--raw", "--no-abbrev", "--no-renames", "--diff-filter=AM", "--format=", "origin/main..HEAD")
    versions = {(line.split()[3], line.split("\t", 1)[1]) for line in log.splitlines() if line.startswith(":")}
    for blob, name in sorted(versions, key=lambda item: item[1]):
        place = f"{name} (commit content {blob[:7]})"
        problems += [p.replace(name, place, 1) for p in scan_name(name, int(git("cat-file", "-s", blob)))]
        problems += scan_text(place, git("cat-file", "blob", blob))
    return Result(problems, f"{len(names)} files, {len(versions)} file versions in new commits")


def anchors(markdown: str) -> set:
    """Heading anchors as GitHub builds them."""
    headings = re.findall(r"^#+ +(.+?) *$", re.sub(r"```.*?```", "", markdown, flags=re.DOTALL), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def check_links() -> Result:
    problems, count = [], 0
    for name in (n for n in project_files() if n.endswith(".md")):
        path = ROOT / name
        text = path.read_text(encoding="utf-8")
        for target in re.findall(r"\]\((?![a-z]+:)([^)\s]+)\)", re.sub(r"```.*?```", "", text, flags=re.DOTALL)):
            count += 1
            file, _, anchor = target.partition("#")
            linked = path.parent / file if file else path
            if not linked.exists():
                problems.append(f"{name}: missing file {target}")
            elif anchor and linked.suffix == ".md" and anchor not in anchors(linked.read_text(encoding="utf-8")):
                problems.append(f"{name}: missing heading {target}")
    return Result(problems, f"{count} internal links")


def judge_tests(report: str, pipeline_expected: bool) -> Result:
    """Skipped tests are not passed tests. Which ones may be skipped depends on the mode."""
    cases = list(ElementTree.fromstring(report).iter("testcase"))
    skipped = {case: case.find("skipped") for case in cases if case.find("skipped") is not None}
    passed = len(cases) - len(skipped)
    problems = []
    if not cases:
        problems.append("no test was collected")
    if pipeline_expected:
        problems += [f"skipped: {c.get('name')} ({s.get('message')})" for c, s in skipped.items()]
        if not any("test_pipeline_contract" in case.get("classname", "") for case in cases):
            problems.append("the contract tests with the pipeline are missing")
        return Result(problems, f"{passed} passed, {len(skipped)} skipped; no skip is accepted")
    problems += [
        f"skipped for another reason than the missing pipeline: {c.get('name')} ({s.get('message')})"
        for c, s in skipped.items()
        if s.get("message") != PIPELINE_SKIP
    ]
    if not skipped:
        problems.append("no test was skipped, so the pipeline was present: this was not a standalone run")
    return Result(problems, f"{passed} passed, {len(skipped)} skipped because they need the pipeline")


def run_tests(folder: Path, pipeline_expected: bool, **extra_env: str) -> Result:
    """All tests except those of the MCP server, which have their own check."""
    python = tool("pytest")
    with tempfile.TemporaryDirectory() as temporary:
        report = Path(temporary) / "report.xml"
        result = run(
            *(python, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", f"--ignore={MCP_TESTS}"),
            cwd=folder,
            **extra_env,
        )
        if result.returncode:
            return Result([result.stdout.strip()[-6000:]])
        return judge_tests(report.read_text(encoding="utf-8"), pipeline_expected)


def hide_pipeline(folder: Path) -> Dict[str, str]:
    """Environment in which the pipeline cannot be imported, even if a copy is installed."""
    package = folder / "perturbseq_pipeline"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('raise ImportError("hidden for the standalone check")\n')
    return {"PYTHONPATH": str(folder)}


def check_tests_standalone() -> Result:
    with tempfile.TemporaryDirectory() as temporary:
        hidden = hide_pipeline(Path(temporary) / "hidden")
        return run_tests(copy_project(Path(temporary) / "copy"), pipeline_expected=False, **hidden)


def pipeline_problems() -> List[str]:
    """The clone must exist, have the pinned commit and no changes, and be the copy that Python imports."""
    if not (PIPELINE / ".git").exists():
        return [f"{PIPELINE_SKIP}: see docs/installation.md, or use --mode standalone"]
    problems = []
    commit = git("rev-parse", "HEAD", cwd=PIPELINE).strip()
    if commit != PIPELINE_COMMIT:
        problems.append(f"the pipeline clone is at {commit}, pinned is {PIPELINE_COMMIT}")
    if git("status", "--porcelain", "--untracked-files=no", cwd=PIPELINE).strip():
        problems.append("the pipeline clone has uncommitted changes")
    code = "from perturbseq_pipeline import config, run_manifest; print(config.__file__)"
    result = run(sys.executable, "-c", code, PYTHONPATH=str(PIPELINE / "src"))
    imported = result.stdout.strip().splitlines()[-1:] or [""]
    if result.returncode or not Path(imported[0]).resolve().is_relative_to(PIPELINE.resolve()):
        problems.append(f"Python does not import the pipeline from workspace/: {imported[0]}")
    return problems


def check_tests_integration() -> Result:
    problems = pipeline_problems()
    return Result(problems) if problems else run_tests(ROOT, pipeline_expected=True)


def check_mcp() -> Result:
    """Start the MCP server as a client does, and use it over standard input and output. No AI model is involved."""
    if not (ROOT / MCP_TESTS).is_file():
        return Result([], "this commit has no MCP server")
    result = run(tool("mcp"), "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", MCP_TESTS)
    summary = (result.stdout.strip().splitlines() or [""])[-1]
    if result.returncode or "passed" not in summary or "skipped" in summary:
        return Result([result.stdout.strip()[-6000:]])
    return Result([], f"{summary}; real client and server processes, no AI model")


# (command, files below examples/, expected values, fields that must not be empty)
DEMONSTRATIONS = (
    ("plan", ("01_donor_replicates",), {"current": "AWAITING_APPROVAL", "plan.experimental_unit": "donor_id"}, ()),
    ("plan", ("02_missing_unit",), {"current": "NEEDS_CLARIFICATION", "plan": None}, ("questions",)),
    ("plan", ("03_one_donor",), {"current": "BLOCKED", "plan": None}, ("restrictions",)),
    ("plan", ("04_organoid_pools",), {"current": "AWAITING_APPROVAL", "plan.experimental_unit": "pool_id"}, ()),
    ("preview", ("01_donor_replicates",), {"status.configuration": "INCOMPLETE"}, ("missing",)),
    (
        "preview",
        ("01_donor_replicates", "runtime/conflict"),
        {"status.configuration": "CONFLICTING", "status.pipeline_validation": "NOT_CHECKED"},
        ("conflicts",),
    ),
    (
        "preview",
        ("01_donor_replicates", "runtime/demo"),
        {"status.configuration": "COMPLETE", "status.pipeline_validation": "<by mode>"},
        ("limitations",),
    ),
)


def lookup(data: object, path: str) -> object:
    for key in path.split("."):
        data = data.get(key) if isinstance(data, dict) else None
    return data


def check_demonstrations(with_pipeline: bool) -> Result:
    """Compare the JSON output. Exit code 0 alone says nothing, because a refusal is also a valid result."""
    problems = pipeline_problems() if with_pipeline else []
    if problems:
        return Result(problems)
    with tempfile.TemporaryDirectory() as temporary:
        other = PIPELINE / "src" if with_pipeline else hide_pipeline(Path(temporary) / "hidden")["PYTHONPATH"]
        paths = os.pathsep.join([str(ROOT / "src"), str(other)])
        for command, files, expected, filled in DEMONSTRATIONS:
            request, *runtime = [ROOT / "examples" / f"{file}.json" for file in files]
            options = ["--runtime", runtime[0]] if runtime else []
            result = run(sys.executable, "-m", "perturbseq_agent.cli", command, request, *options, PYTHONPATH=paths)
            name = f"{command} {' + '.join(files)}"
            if result.returncode:
                problems.append(f"{name}: exit code {result.returncode}: {result.stdout.strip()[-500:]}")
                continue
            output = json.loads(result.stdout)
            if command == "preview":
                expected = {**expected, "status.execution": "NOT_AUTHORIZED"}
            for path, value in expected.items():
                if value == "<by mode>":
                    value = "PASSED" if with_pipeline else "NOT_CHECKED"
                if lookup(output, path) != value:
                    problems.append(f"{name}: {path} is {lookup(output, path)!r}, expected {value!r}")
            problems += [f"{name}: {path} is empty" for path in filled if not lookup(output, path)]
    return Result(problems, f"{len(DEMONSTRATIONS)} examples")


def check_evaluation() -> Result:
    """Scenario files and deterministic answers of the software. No AI assistant is involved."""
    script = ROOT / "scripts" / "evaluate_agent.py"
    if not script.is_file():
        return Result([], "this commit has no evaluation scenarios")
    result = run(tool("h5py"), script, "check")  # some scenarios have a synthetic dataset
    return Result([result.stdout.strip()] if result.returncode else [], "scenarios and software reference; no AI model")


def check_package(keep: Optional[Path] = None) -> Result:
    """Build, check the metadata, install the wheel into a new environment and use it there."""
    builder, checker = tool("build"), tool("twine")
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary)
        source, dist, outside = copy_project(base / "source"), base / "dist", base / "outside"
        outside.mkdir()
        built = run(builder, "-m", "build", "--outdir", dist, source, cwd=outside)
        if built.returncode:
            return Result([built.stdout.strip()[-4000:]])
        files = sorted(dist.iterdir())
        metadata = run(checker, "-m", "twine", "check", "--strict", *files, cwd=outside)
        if metadata.returncode:
            return Result([metadata.stdout.strip()])

        (wheel,) = dist.glob("*.whl")
        packed = {name for name in zipfile.ZipFile(wheel).namelist() if name.endswith(".py")}
        modules = {path.relative_to(source / "src").as_posix() for path in (source / "src").rglob("*.py")}
        if packed != modules:
            return Result([f"wheel and src/ differ: {sorted(packed ^ modules)}"])

        venv.create(base / "env", with_pip=True)
        scripts = base / "env" / ("Scripts" if os.name == "nt" else "bin")
        installed = run(scripts / "python", "-m", "pip", "install", "--no-index", "--no-deps", wheel, cwd=outside)
        if installed.returncode:
            return Result([installed.stdout.strip()])
        request = source / "examples" / "01_donor_replicates.json"
        smoke = run(scripts / "perturbseq-agent", "plan", request, cwd=outside)
        if smoke.returncode or json.loads(smoke.stdout)["current"] != "AWAITING_APPROVAL":
            return Result([f"the installed command failed: {smoke.stdout.strip()[-2000:]}"])
        # Installed without h5py: planning works, and inspection names what is missing.
        look = run(scripts / "perturbseq-agent", "inspect", request, cwd=outside)
        if look.returncode != 2 or "MISSING_DEPENDENCY" not in look.stdout:
            return Result([f"inspection without h5py gives no clear message: {look.stdout.strip()[-2000:]}"])
        if (source / MCP_TESTS).is_file():
            server = run(scripts / "perturbseq-agent", "mcp", "--studies-dir", outside / "studies", cwd=outside)
            if server.returncode != 2 or "MISSING_DEPENDENCY" not in server.stdout:
                return Result(
                    [f"the server without the MCP SDK gives no clear message: {server.stdout.strip()[-2000:]}"]
                )
        if keep:
            keep.mkdir(parents=True, exist_ok=True)
            for file in files:
                shutil.copy2(file, keep)
        return Result([], ", ".join(f"{file.name} ({file.stat().st_size:,} bytes)" for file in files))


# --- Command line -----------------------------------------------------------------

CHECKS = {
    "syntax": ("any", check_syntax),
    "lint": ("any", check_lint),
    "hygiene": ("any", check_hygiene),
    "links": ("any", check_links),
    "evaluation": ("any", check_evaluation),
    "tests-standalone": ("standalone", check_tests_standalone),
    "demo-standalone": ("standalone", lambda: check_demonstrations(with_pipeline=False)),
    "tests-integration": ("integration", check_tests_integration),
    "demo-integration": ("integration", lambda: check_demonstrations(with_pipeline=True)),
    "mcp": ("any", check_mcp),
    "package": ("any", check_package),
}


def execute(name: str, function) -> Tuple[str, str, Result]:
    try:
        result = function()
    except NotRun as error:
        return name, "NOT RUN", Result([], str(error))
    except Exception as error:  # a broken check must fail, not disappear
        return name, "FAILED", Result([f"{type(error).__name__}: {error}"])
    return name, "FAILED" if result.problems else "PASSED", result


def check_commits(commits: Dict[str, str], arguments: List[str]) -> int:
    """Run the checks for a temporary copy of each commit."""
    global ROOT, PIPELINE
    before, failed = (ROOT, PIPELINE), False
    for commit, name in commits.items():
        print(f"\n{name}: commit {git('rev-parse', '--short', commit, cwd=HOME).strip()}", flush=True)
        with tempfile.TemporaryDirectory() as temporary:
            copy = Path(temporary).resolve() / "commit"
            snapshot(commit, copy)
            ROOT, PIPELINE = copy, copy / "workspace" / "perturbseq-pipeline"
            try:
                failed |= bool(main([*arguments, "--strict"]))
            finally:
                ROOT, PIPELINE = before
    return int(failed)


def main(arguments: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Quality checks for a change that will be published.")
    parser.add_argument("--mode", choices=("all", "standalone", "integration"), default="all")
    parser.add_argument("--only", nargs="+", choices=CHECKS, metavar="CHECK", help=", ".join(CHECKS))
    parser.add_argument("--dist", type=Path, help="keep the built package in this folder")
    parser.add_argument("--strict", action="store_true", help="a missing tool is a failure")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--commit", help="check this commit instead of the working files; implies --strict")
    what.add_argument("--pre-push", action="store_true", help="check the commits that Git names on standard input")
    options = parser.parse_args(arguments if arguments is None else list(arguments))

    if options.commit or options.pre_push:
        commits = pushed_commits(sys.stdin) if options.pre_push else {options.commit: options.commit}
        forward = ["--mode", options.mode, *(["--only", *options.only] if options.only else [])]
        return check_commits(commits, forward + (["--dist", str(options.dist.resolve())] if options.dist else []))

    chosen = {n: f for n, (mode, f) in CHECKS.items() if "all" == options.mode or mode in ("any", options.mode)}
    if options.only:
        chosen = {name: CHECKS[name][1] for name in options.only}
    if "package" in chosen:
        chosen["package"] = lambda: check_package(options.dist and options.dist.resolve())

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda item: execute(*item), chosen.items()))

    for name, state, result in outcomes:
        print(f"{state:<8} {name:<18} {result.summary}".rstrip())
        for problem in result.problems:
            print("    " + problem.replace("\n", "\n    "))
    failed = [name for name, state, _ in outcomes if state == "FAILED"]
    missing = [name for name, state, _ in outcomes if state == "NOT RUN"]
    if not options.only and ROOT == HOME and git("status", "--porcelain").strip():
        print("\nNote: there are uncommitted changes. They were checked, but a push would not contain them.")
    if missing:
        print(f"\nNOT RUN, so not verified: {', '.join(missing)}")
    if failed or (missing and (options.only or options.strict)):
        print(f"\nFAILED: {', '.join(failed or missing)}. Do not push.")
        return 1
    print("\nNo check failed." if missing else "\nAll selected checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
