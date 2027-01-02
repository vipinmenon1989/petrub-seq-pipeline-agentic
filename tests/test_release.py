"""The version of the program, the files of a release, and the workflow that prepares one. Nothing is published."""

import re
from pathlib import Path

import check_quality
import prepare_release
import pytest
from prepare_release import ReleaseError, prepare

import perturbseq_agent
from perturbseq_agent import cli

ROOT = Path(__file__).parents[1]
VERSION = perturbseq_agent.__version__
RELEASE = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
PROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def project(tmp_path, version="0.2.0b1", date="2027-02-01"):
    """A small project with a changelog and the two files of a package."""
    package = tmp_path / "src/perturbseq_agent/__init__.py"
    package.parent.mkdir(parents=True)
    package.write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    new = "New [things](docs/new.md#one)."
    text = f"# Changelog\n\n## {version} ({date})\n\n{new}\n\n## 0.1.0 (2027-01-01)\n\nOld things.\n"
    (tmp_path / "CHANGELOG.md").write_text(text, encoding="utf-8")
    (tmp_path / "dist").mkdir()
    for name in (f"perturbseq_agent-{version}-py3-none-any.whl", f"perturbseq_agent-{version}.tar.gz"):
        (tmp_path / "dist" / name).write_text(name, encoding="utf-8")
    return tmp_path


def test_the_program_reports_its_version(capsys):
    with pytest.raises(SystemExit) as end:
        cli.main(["--version"])
    assert end.value.code == 0
    assert capsys.readouterr().out.strip() == f"perturbseq-agent {VERSION}"


def test_the_changelog_describes_the_present_version():
    assert prepare_release.program_version() == VERSION
    text = prepare_release.changes(VERSION)
    assert check_quality.PIPELINE_COMMIT in text and "Known limitations" in text


def test_a_release_folder_is_complete_and_checked(tmp_path, capsys):
    root, output = project(tmp_path), tmp_path / "release"
    assert prepare(root / "dist", output, "v0.2.0b1", root) == "0.2.0b1"
    assert len(list(output.iterdir())) == 4
    for line in (output / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ")
        assert digest == prepare_release.hashlib.sha256((output / name).read_bytes()).hexdigest()
    notes = (output / "RELEASE_NOTES.md").read_text()
    assert "a prerelease for testing" in notes and "Old things." not in notes
    assert "blob/v0.2.0b1/docs/installation.md" in notes and "blob/v0.2.0b1/docs/new.md#one" in notes
    assert prepare_release.main(["--dist", "missing", "--output", str(tmp_path / "other")]) == 1
    assert "Not prepared" in capsys.readouterr().err and not (tmp_path / "other").exists()


@pytest.mark.parametrize(
    "change, tag, message",
    [
        ({}, "v0.2.0", "the program has the version"),
        ({"date": "not released"}, "v0.2.0b1", "needs the date"),
        ({"version": "0.2-beta"}, None, "is not a version"),
    ],
)
def test_parts_of_different_versions_are_refused(tmp_path, change, tag, message):
    root = project(tmp_path, **change)
    with pytest.raises(ReleaseError, match=message):
        prepare(root / "dist", tmp_path / "release", tag, root)
    assert not (tmp_path / "release").exists()


def test_other_files_beside_the_package_are_refused(tmp_path):
    root = project(tmp_path)
    (root / "dist" / "private_settings.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ReleaseError, match="must contain"):
        prepare(root / "dist", tmp_path / "release", None, root)


def test_the_release_workflow_is_deliberate_and_cannot_publish():
    """Only a tag or a person starts it, one job may write, and that job creates a draft."""
    started = RELEASE.split("\non:\n")[1].split("\npermissions:")[0]
    assert re.findall(r"^  (\w+):", started, re.M) == ["push", "workflow_dispatch"]
    assert 'tags: ["v*"]' in started and "branches" not in started
    assert "uses: ./.github/workflows/ci.yml" in RELEASE and "workflow_call:" in CI
    actions = [action for action in re.findall(r"uses: (\S+)", RELEASE) if not action.startswith("./")]
    assert all(re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", action) for action in actions)
    before, draft = RELEASE.split("\n  draft:\n")
    assert "write" not in re.sub(r"#.*", "", before).replace("write checksums and release notes", "")
    assert "if: github.event_name == 'push' && github.ref_type == 'tag'" in draft and "--draft" in draft
    assert "secrets." not in RELEASE and not re.search(r"twine upload|pypi-publish|docker push|apptainer push", RELEASE)
    assert "name: perturbseq-agent-package" in RELEASE and "name: perturbseq-agent-package" in CI


def test_the_package_option_for_runs_has_what_the_pipeline_check_needs():
    def packages(name):
        return set(re.findall(r'"([^"]+)"', re.search(rf"^{name} = \[(.*)\]$", PROJECT, re.M)[1]))

    assert packages("execution") == packages("pipeline-check") | packages("inspect")
