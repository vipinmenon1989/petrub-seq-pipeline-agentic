"""The quality checks must fail when they should. A check that always passes protects nothing."""

import re
import sys
from pathlib import Path

import check_quality
import pytest

ROOT = Path(__file__).parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def report(*cases):
    """A test report with (module, reason for skipping or None)."""
    rows = [
        f'<testcase classname="tests.{module}" name="t">'
        + (f'<skipped message="{reason}"/>' if reason else "")
        + "</testcase>"
        for module, reason in cases
    ]
    return f"<testsuites><testsuite>{''.join(rows)}</testsuite></testsuites>"


NEEDED = check_quality.PIPELINE_SKIP
CONTRACT = "test_pipeline_contract"


@pytest.mark.parametrize(
    "cases, with_pipeline, accepted",
    [
        ([("test_agent", None), (CONTRACT, None)], True, True),
        ([("test_agent", None), (CONTRACT, NEEDED)], True, False),
        ([("test_agent", None)], True, False),
        ([("test_agent", None), (CONTRACT, NEEDED)], False, True),
        ([("test_agent", "another reason"), (CONTRACT, NEEDED)], False, False),
        ([("test_agent", None), (CONTRACT, None)], False, False),
        ([], False, False),
    ],
    ids=["all ran", "silent skip", "contract missing", "standalone", "other skip", "not standalone", "no tests"],
)
def test_skipped_tests_are_judged_by_mode(cases, with_pipeline, accepted):
    assert (not check_quality.judge_tests(report(*cases), with_pipeline).problems) is accepted


# The examples are put together here, so that this file does not contain what it searches for.
@pytest.mark.parametrize(
    "text, kind",
    [
        ("data: /ho" + "me/someone/project", "personal or cluster path"),
        ("-----BEGIN RSA " + "PRIVATE KEY-----", "private key"),
        ("x = gh" + "p_" + "a1" * 18, "access token"),
        ("db_pass" + 'word = "correct-horse-battery"', "assigned secret"),
    ],
)
def test_private_content_is_found_but_never_printed(text, kind):
    assert check_quality.scan_text("file.md", f"first line\n{text}") == [f"file.md:2: {kind}"]


@pytest.mark.parametrize("name", ["CLAUDE.local.md", ".claude/settings.local.json", ".env", "a/.env.prod", "k.pem"])
def test_private_files_are_found_by_name(name):
    assert check_quality.scan_name(name, 10)


def test_size_counts_and_not_the_file_type():
    assert check_quality.scan_name("notes.txt", check_quality.MAX_BYTES + 1)
    assert not check_quality.scan_name("notes.txt", 10)
    assert not check_quality.scan_name(".env.example", 10)


def test_a_missing_tool_is_not_a_pass(monkeypatch, capsys):
    def missing(module):
        raise check_quality.NotRun(module)

    monkeypatch.setattr(check_quality, "tool", missing)
    assert check_quality.main(["--only", "lint"]) == 1
    assert "NOT RUN" in capsys.readouterr().out


@pytest.mark.parametrize(
    "output, accepted",
    [("print('17 passed in 1s')", True), ("print('1 skipped')", False), ("print('2 passed, 1 skipped')", False)],
)
def test_skipped_server_tests_are_not_a_pass(output, accepted, monkeypatch):
    monkeypatch.setattr(check_quality, "tool", lambda module: sys.executable)
    real = check_quality.run
    monkeypatch.setattr(check_quality, "run", lambda *command, **options: real(sys.executable, "-c", output))
    assert (not check_quality.check_mcp().problems) is accepted


def test_a_push_names_its_commits_and_a_deleted_branch_has_none():
    lines = ["refs/heads/a 1a refs/heads/a 00\n", "(delete) 00 refs/heads/b 2b\n"]
    assert check_quality.pushed_commits(lines) == {"1a": "refs/heads/a"}


def test_the_commit_is_checked_and_not_the_working_file(tmp_path):
    source, copy = tmp_path / "source", tmp_path / "copy"
    source.mkdir()

    def git(*arguments):
        return check_quality.git("-c", "user.name=t", "-c", "user.email=t@example.org", *arguments, cwd=source).strip()

    git("init", "--quiet")
    for text in ("published", "committed"):
        (source / "file.txt").write_text(text)
        git("add", "file.txt")
        git("commit", "--quiet", "-m", text)
    git("update-ref", "refs/remotes/origin/main", "HEAD~1")
    (source / "file.txt").write_text("not committed")

    check_quality.snapshot(git("rev-parse", "HEAD"), copy, source)
    assert (copy / "file.txt").read_text() == "committed"
    assert check_quality.git("rev-parse", "origin/main", cwd=copy).strip() == git("rev-parse", "HEAD~1")


def test_a_broken_check_fails():
    assert check_quality.execute("x", lambda: 1 / 0)[1] == "FAILED"


def test_the_pipeline_commit_is_the_same_everywhere():
    commit = check_quality.PIPELINE_COMMIT
    assert re.findall(r"PIPELINE_COMMIT: (\w+)", WORKFLOW) == [commit]
    names = ("README.md", "CHANGELOG.md", "docs/installation.md", "src/perturbseq_agent/execution.py")
    files = [ROOT / name for name in names]
    files += [*(ROOT / "examples/execution").glob("settings*.json"), ROOT / "examples/demonstration/direct_run.sbatch"]
    for file in files:
        assert set(re.findall(r"\b[0-9a-f]{40}\b", file.read_text(encoding="utf-8"))) == {commit}, file.name


def test_the_workflow_runs_every_check_and_pins_every_action():
    used = {name for line in re.findall(r"--only ([\w -]+?)(?: --dist.*)?$", WORKFLOW, re.M) for name in line.split()}
    assert used == set(check_quality.CHECKS)
    actions = re.findall(r"uses: (\S+)", WORKFLOW)
    assert actions and all(re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", action) for action in actions)
    jobs = re.findall(r"^  ([\w-]+):\n    name:", WORKFLOW, re.M)
    last = re.search(r"if: always\(\)\n    needs: \[(.+)\]", WORKFLOW)
    assert set(last[1].split(", ")) == set(jobs) - {"ci-passed"}
