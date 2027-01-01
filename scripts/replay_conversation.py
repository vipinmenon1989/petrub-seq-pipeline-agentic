"""Replay a written conversation through the real commands. No language model takes part.

    python scripts/replay_conversation.py evals/conversations/complete_question.json scratch/demo
    python scripts/replay_conversation.py CONVERSATION FOLDER --dataset FILE --runtime RUNTIME

The file plays the part of the assistant: its interpretations were written by hand. The replay shows what the software
does with them. It says nothing about how well Codex, Claude Code or another model would interpret the question.
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from perturbseq_agent import cli  # noqa: E402

GENERATED = "generated:"


def command(*arguments: object) -> str:
    """Run one command of the program, as a user would, and return its output."""
    output = StringIO()
    with redirect_stdout(output), redirect_stderr(StringIO()) as errors:
        code = cli.main([str(argument) for argument in arguments])
    if code:
        raise SystemExit(f"{' '.join(map(str, arguments))}: exit code {code}\n{errors.getvalue()}")
    return output.getvalue()


def replay(
    conversation: Path,
    folder: Path,
    dataset: Optional[Path] = None,
    runtime: Optional[Path] = None,
    steps: Optional[int] = None,
) -> str:
    """The transcript. The folder gets the study record and, if everything is confirmed, the request."""
    data = json.loads(conversation.read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True)
    record, profile, request = (folder / name for name in ("conversation.study.json", "profile.json", "request.json"))
    parts = [data["title"], data["note"]]
    if dataset is None and (data["dataset"] or "").startswith(GENERATED):
        import make_demo_dataset  # needs h5py, which a conversation without a file does not

        dataset = make_demo_dataset.write(folder / "screen.h5ad", data["dataset"][len(GENERATED) :])
    for step in data["steps"][:steps]:
        action, turn = step["action"], step["turn"]
        said = turn.get("question") or turn.get("message")
        if said:
            parts.append(f"RESEARCHER: {said}")
        options: List[object] = []
        if action == "propose" and dataset and not profile.exists():
            command("inspect", dataset, "--text", "--export", profile)
            options = ["--profile", profile]
        file = folder / "turn.json"
        file.write_text(json.dumps(turn), encoding="utf-8")
        parts.append(f"[study {action}]\n" + command("study", action, record, file, *options, "--text"))
        file.unlink()
    state = json.loads(command("study", "show", record))["assessment"]["status"]
    if state == "READY_FOR_PLANNING":
        command("study", "request", record, "--export", request, "--text")
        parts.append("[plan]\n" + command("plan", request, "--text"))
        options = ["--runtime", runtime] if runtime else []
        parts.append("[preview]\n" + command("preview", request, *options, "--text"))
    return "\n\n".join(part.rstrip() for part in parts) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay a written conversation. No language model takes part.")
    parser.add_argument("conversation", type=Path)
    parser.add_argument("folder", type=Path, help="a new folder for the record")
    parser.add_argument("--dataset", type=Path, help="an .h5ad file to use instead of the synthetic one")
    parser.add_argument("--runtime", type=Path, help="runtime settings for the preview")
    parser.add_argument("--steps", type=int, help="stop after this number of steps")
    print(replay(**vars(parser.parse_args())), end="")
