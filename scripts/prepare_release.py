"""Check a version and write the files of a release. It publishes nothing and changes no Git tag.

    python scripts/prepare_release.py --dist dist --output release [--tag v0.1.0b1]

Takes the built package from --dist (python scripts/check_quality.py --only package --dist dist). The version of the
program, the package files, CHANGELOG.md and, if given, the tag must agree. The new folder then holds the package,
SHA256SUMS and RELEASE_NOTES.md. docs/releasing.md explains the whole process.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
from pathlib import Path
from typing import Iterable, List, Optional

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic"
#: The versions that this project uses: 0.1.0, or with a1, b1 or rc1 for a prerelease.
VERSION = re.compile(r"\d+\.\d+\.\d+((?:a|b|rc)\d+)?")


class ReleaseError(ValueError):
    """Something does not belong to one version."""


def program_version(root: Path = ROOT) -> str:
    text = (root / "src/perturbseq_agent/__init__.py").read_text(encoding="utf-8")
    version = re.search(r'^__version__ = "(.+)"$', text, re.MULTILINE)[1]
    if not VERSION.fullmatch(version):
        raise ReleaseError(f"{version!r} is not a version like 0.1.0 or 0.1.0b1")
    return version


def is_prerelease(version: str) -> bool:
    return bool(VERSION.fullmatch(version)[1])


def changes(version: str, root: Path = ROOT, dated: bool = False) -> str:
    """The section of CHANGELOG.md for this version. With ``dated``, it must have a date."""
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    section = re.search(rf"^## {re.escape(version)} \(([^)\n]+)\)\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not section:
        raise ReleaseError(f"CHANGELOG.md has no section '## {version} (date)'")
    if dated and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", section[1]):
        raise ReleaseError(f"CHANGELOG.md says '{section[1]}' for {version}. A tag needs the date of the release")
    return section[2].strip()


def package_files(dist: Path, version: str) -> List[Path]:
    """Exactly one wheel and one source archive of this version, and nothing else."""
    expected = {f"perturbseq_agent-{version}-py3-none-any.whl", f"perturbseq_agent-{version}.tar.gz"}
    found = {path.name for path in dist.iterdir()} if dist.is_dir() else set()
    if found != expected:
        raise ReleaseError(f"{dist} must contain {sorted(expected)}, found {sorted(found)}")
    return [dist / name for name in sorted(expected)]


def notes(version: str, text: str, sums: str) -> str:
    wheel = f"perturbseq_agent-{version}-py3-none-any.whl"
    kind = "a prerelease for testing" if is_prerelease(version) else "a release"
    files = f"{REPOSITORY}/blob/v{version}"
    text = text.replace("](docs/", f"]({files}/docs/")  # the page of a release has no files next to it
    return f"""This is {kind}. The package contains the program, and its source archive also some tests. For the skills,
examples and instructions of AI assistants, clone the repository at the tag `v{version}`.

{text}

## Install

Download the files below into one folder. Python 3.11 or later is needed for the MCP server, 3.10 for planning only.

```bash
sha256sum --check --ignore-missing SHA256SUMS
python3.11 -m venv perturbseq-agent
perturbseq-agent/bin/python -m pip install "./{wheel}[mcp,execution]"
perturbseq-agent/bin/perturbseq-agent --version
```

Without `[mcp,execution]`, only planning is installed, and no other package. The
[installation guide]({files}/docs/installation.md) explains the options and the scientific pipeline, which is a separate
project.

## Checksums

```text
{sums.strip()}
```
"""


def prepare(dist: Path, output: Path, tag: Optional[str] = None, root: Path = ROOT) -> str:
    """Write the release folder and return the version."""
    version = program_version(root)
    if tag is not None and tag != f"v{version}":
        raise ReleaseError(f"the tag is {tag!r}, but the program has the version {version}")
    text, files = changes(version, root, dated=tag is not None), package_files(dist, version)
    output.mkdir(parents=True)
    sums = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in files)
    for path in files:
        shutil.copy2(path, output)
    (output / "SHA256SUMS").write_text(sums, encoding="utf-8")
    (output / "RELEASE_NOTES.md").write_text(notes(version, text, sums), encoding="utf-8")
    return version


def main(arguments: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Check a version and write the files of a release.")
    parser.add_argument("--dist", type=Path, required=True, help="folder with the built package")
    parser.add_argument("--output", type=Path, required=True, help="a new folder for the release files")
    parser.add_argument("--tag", help="the Git tag that the release will have")
    options = parser.parse_args(arguments)
    try:
        version = prepare(options.dist, options.output, options.tag)
    except (ReleaseError, FileExistsError) as error:
        print(f"Not prepared: {error}", file=sys.stderr)
        return 1
    kind = "prerelease" if is_prerelease(version) else "release"
    print(f"Prepared {kind} {version} in {options.output}. Nothing was published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
