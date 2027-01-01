"""Runs inside the job: checks that the files are the approved ones, then starts the scientific pipeline.

A job can wait for days, so a check at submission is not enough. This file is copied next to the job and started with
the Python of the container. It therefore uses only the standard library and imports nothing of this package.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

#: Exit codes of the job script and of this file. The pipeline itself ends with 0, 1 or 2.
EXIT_CODES = {
    80: "INPUT_MISSING",
    81: "INPUT_CHANGED",
    82: "CONFIGURATION_CHANGED",
    83: "CONTAINER_MISSING",
    84: "CONTAINER_CHANGED",
    85: "ALREADY_STARTED",
    86: "PERMISSION_DENIED",
    87: "APPTAINER_MISSING",
}
FULL = "sha256 of the whole file"
SAMPLE = "sampled: sha256 of 64 blocks, with size and time, not of the whole file"
FULL_BELOW = 2 * 1024**3
BLOCK, BLOCKS = 1024**2, 64


def file_identity(path: Path, method: Optional[str] = None) -> Dict[str, Any]:
    """Identify a file. Reading a file of 100 GB completely takes minutes, so large files are sampled.

    ``method`` says which of the two was done. A sample is no proof that the complete file is the same.
    """
    with open(path, "rb") as file:
        facts = os.fstat(file.fileno())
        size = facts.st_size
        method = method or (FULL if size <= FULL_BELOW else SAMPLE)
        digest = hashlib.sha256()
        if method == FULL:
            for block in iter(lambda: file.read(BLOCK), b""):
                digest.update(block)
        else:
            for number in range(BLOCKS):
                file.seek(max(0, size - BLOCK) * number // (BLOCKS - 1))
                digest.update(file.read(BLOCK))
    return {
        "path": str(path),
        "size_bytes": size,
        "modified_ns": facts.st_mtime_ns,
        "method": method,
        "sha256": digest.hexdigest(),
    }


def same_file(approved: Mapping[str, Any], found: Mapping[str, Any]) -> bool:
    """A sample can miss a change in the middle, so there the time of the last change counts as well."""
    keys = ["path", "size_bytes", "method", "sha256"] + (["modified_ns"] if approved["method"] != FULL else [])
    return all(approved[key] == found[key] for key in keys)


def _write(path: Path, content: Mapping[str, Any]) -> None:
    """Create a file that must not exist yet."""
    with open(path, "x", encoding="utf-8") as file:
        json.dump(content, file, indent=2)


def _problem(job: Mapping[str, Any]) -> int:
    """The exit code for the first difference to the approved execution, or 0."""
    try:
        for approved, missing, changed in ((job["input"], 80, 81), (job["configuration"], 82, 82)):
            path = Path(approved["path"])
            if not path.is_file():
                return missing
            if not same_file(approved, file_identity(path, approved["method"])):
                return changed
        if not os.access(job["output"], os.W_OK):
            return 86
    except PermissionError:
        return 86
    return 0


def main(job_file: str) -> int:
    job = json.loads(Path(job_file).read_text(encoding="utf-8"))
    log = Path(job["log"])
    start = {"job_id": os.environ.get("SLURM_JOB_ID"), "started": time.time(), "python": sys.version.split()[0]}
    try:
        _write(log / "started.json", start)
    except FileExistsError:  # a second job for the same attempt, or an attempt that was given up
        print("This attempt has already been started or was given up. Nothing was run.", file=sys.stderr)
        return 85
    code = _problem(job)
    if code:
        print(f"{EXIT_CODES[code]}: this is not the approved execution. The pipeline was not started.", file=sys.stderr)
    else:
        code = subprocess.run([sys.executable, *job["arguments"]]).returncode
        code = code if code >= 0 else 128 - code  # ended by a signal, in the notation of a shell
    try:
        facts = os.stat(job["input"]["path"])
        unchanged = (facts.st_size, facts.st_mtime_ns) == (job["input"]["size_bytes"], job["input"]["modified_ns"])
    except OSError:
        unchanged = False
    end = {"exit_code": code, "pipeline_started": code not in EXIT_CODES, "input_unchanged": unchanged}
    _write(log / "finished.json", {**end, "finished": time.time()})
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
