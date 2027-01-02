"""The definition of the image and its smoke test. The container program is simulated here and isolates nothing."""

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import check_container
import lock_container
import pytest
from lock_container import LOCK, REQUIREMENTS, lock_lines, versions
from simulated_hpc import SimulatedCluster

ROOT = Path(__file__).parents[1]
DEFINITION = (ROOT / "containers/perturbseq-pipeline.def").read_text(encoding="utf-8")


def test_the_lock_file_covers_the_requirements_with_checksums():
    text = LOCK.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    assert all(re.fullmatch(r"[a-z0-9-]+==\S+ --hash=sha256:[0-9a-f]{64}", line) for line in lines)
    locked, direct = versions(text), versions(REQUIREMENTS.read_text(encoding="utf-8"))
    assert len(locked) == len(lines) and direct and direct.items() <= locked.items()


def test_the_definition_installs_only_locked_packages_on_a_fixed_base():
    assert re.search(r"^From: python@sha256:[0-9a-f]{64}$", DEFINITION, re.MULTILINE)
    assert re.findall(r"pip install .*", DEFINITION) == [
        "pip install --no-cache-dir --only-binary :all: --require-hashes -r /opt/requirements.lock"
    ]
    assert "apt-get" not in DEFINITION
    assert "mktemp -d /tmp/" in DEFINITION  # TMPDIR of the caller can name a folder that the image does not have


def test_a_package_without_a_wheel_is_refused():
    def report(file):
        source = {"url": f"https://example.org/{file}", "archive_info": {"hashes": {"sha256": "0" * 64}}}
        return {"install": [{"metadata": {"name": "Some_Package", "version": "1.0"}, "download_info": source}]}

    assert lock_lines(report("some_package-1.0-py3-none-any.whl")) == [f"some-package==1.0 --hash=sha256:{'0' * 64}"]
    with pytest.raises(ValueError, match="no wheel"):
        lock_lines(report("some_package-1.0.tar.gz"))


@pytest.mark.skipif(sys.platform == "win32", reason="runs need Linux or macOS")
def test_the_smoke_test_notices_a_container_without_isolation(tmp_path, capsys):
    """The simulation starts the command, but protects nothing. Exactly this has to be reported."""
    cluster = SimulatedCluster(tmp_path / "hpc")
    assert check_container.main(cluster.settings_file) == 1
    found = dict(
        re.findall(r"^(PASSED|FAILED)  (\w+)", line)[0][::-1] for line in capsys.readouterr().out.splitlines()[1:]
    )
    assert len(found) == 11
    working = ("container", "pipeline", "command_line", "configuration", "output")
    assert {found[name] for name in working} == {"PASSED"}
    assert {found[name] for name in ("input_read_only", "job_read_only", "isolation")} == {"FAILED"}
    assert not list((tmp_path / "hpc" / "runs").iterdir())


@pytest.mark.skipif(sys.platform == "win32", reason="runs need Linux or macOS")
def test_the_smoke_test_needs_an_image(tmp_path, capsys):
    cluster = SimulatedCluster(tmp_path / "hpc")
    cluster.image.unlink()
    assert check_container.main(cluster.settings_file) == 2
    cluster.settings["environment"] = {"kind": "python", "python": sys.executable}
    cluster.write_settings()
    assert check_container.main(cluster.settings_file) == 2
    assert "not an image" in capsys.readouterr().err


def test_a_changed_requirement_replaces_the_old_version(tmp_path, monkeypatch, capsys):
    """pip is simulated. Only packages that requirements.txt does not name may be fixed by the old lock file."""
    requirements, lock = tmp_path / "requirements.txt", tmp_path / "requirements.lock"
    requirements.write_text("numpy==2.5.0\n")
    lock.write_text("numpy==2.4.6 --hash=sha256:0\nsix==1.17.0 --hash=sha256:0\n")
    monkeypatch.setattr(lock_container, "REQUIREMENTS", requirements)
    monkeypatch.setattr(lock_container, "LOCK", lock)
    monkeypatch.setattr(lock_container.sys, "version_info", (3, 11, 15))
    monkeypatch.setattr(lock_container.platform, "system", lambda: "Linux")
    monkeypatch.setattr(lock_container.platform, "machine", lambda: "x86_64")
    seen, code = [], [1, 0]

    def pip(command, **_):
        seen.append(Path(command[command.index("-c") + 1]).read_text())
        source = {"url": "https://example.org/numpy.whl", "archive_info": {"hashes": {"sha256": "1" * 64}}}
        found = {"install": [{"metadata": {"name": "numpy", "version": "2.5.0"}, "download_info": source}]}
        Path(command[command.index("--report") + 1]).write_text(json.dumps(found))
        return SimpleNamespace(returncode=code.pop(0))

    monkeypatch.setattr(lock_container.subprocess, "run", pip)
    with pytest.raises(SystemExit, match="not changed"):
        lock_container.main(lock)
    assert versions(lock.read_text()) == {"numpy": "2.4.6", "six": "1.17.0"}
    lock_container.main(lock)
    assert seen == ["six==1.17.0\n"] * 2 and versions(lock.read_text()) == {"numpy": "2.5.0"}


def test_the_lock_script_refuses_another_platform(monkeypatch):
    monkeypatch.setattr(lock_container.platform, "machine", lambda: "aarch64")
    with pytest.raises(SystemExit, match="Linux x86-64"):
        lock_container.main(LOCK)
