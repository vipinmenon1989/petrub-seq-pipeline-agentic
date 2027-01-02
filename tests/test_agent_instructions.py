"""The instruction files for AI assistants: valid metadata, existing references, working commands."""

import json
import re
import shlex
from pathlib import Path

import make_demo_dataset
import pytest

from perturbseq_agent import cli

ROOT = Path(__file__).parents[1]
NAMES = ("perturbseq-ask", "perturbseq-inspect", "perturbseq-plan", "perturbseq-preview", "perturbseq-run")
SKILLS = [ROOT / folder / "skills" / name / "SKILL.md" for folder in (".agents", ".claude") for name in NAMES]
DOCUMENTS = [ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "docs/usage.md", *SKILLS]


def label(path):
    return str(path.relative_to(ROOT))


def metadata(path):
    """The front matter. Only 'key: value' lines are used here, so no YAML package is needed."""
    _, head, body = path.read_text(encoding="utf-8").split("---\n", 2)
    assert body.strip()
    return dict(line.split(": ", 1) for line in head.splitlines())


@pytest.mark.parametrize("path", SKILLS, ids=label)
def test_skill_metadata_follows_the_agent_skills_specification(path):
    fields = metadata(path)
    assert set(fields) <= {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
    assert fields["name"] == path.parent.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fields["name"]) and len(fields["name"]) <= 64
    assert 0 < len(fields["description"]) <= 1024 and len(fields["compatibility"]) <= 500
    for value in fields.values():
        assert ": " not in value and " #" not in value, "needs quotation marks in YAML"


@pytest.mark.parametrize("name", NAMES)
def test_both_assistants_get_the_same_skill(name):
    shared, pointer = (ROOT / folder / "skills" / name / "SKILL.md" for folder in (".agents", ".claude"))
    assert metadata(shared) == metadata(pointer)
    assert f"](../../../.agents/skills/{name}/SKILL.md)" in pointer.read_text(encoding="utf-8")


def test_every_client_example_starts_the_same_server():
    """Clients differ in the format of their file, not in the command, the folders or the permissions."""
    folder, starts = ROOT / "examples/mcp", []
    for name in ("claude-code.mcp.json", "antigravity.mcp_config.json"):
        server = json.loads((folder / name).read_text(encoding="utf-8"))["mcpServers"]["perturbseq"]
        starts.append([server["command"], *server["args"], server["env"]["PYTHONPATH"]])
    codex = (folder / "codex.config.toml").read_text(encoding="utf-8")
    parts = (r"^command = (.+?)$", r"^args = \[(.+?)\]$", r"PYTHONPATH = (.+?) }")
    starts.append(re.findall('"([^"]+)"', " ".join(re.search(p, codex, re.M | re.S)[1] for p in parts)))
    for start in starts:
        start[:] = [re.sub(r"\$\{\w+:-(.+)\}", r"\1", part).split("-agentic/")[-1] for part in start]
    assert starts[0] == starts[1] == starts[2] and starts[0][0] == ".venv-mcp/bin/python"
    assert "--execution" not in starts[0], "runs are enabled by the researcher, not by an example"


def test_claude_imports_the_shared_instructions():
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8").split() == ["@AGENTS.md"]


@pytest.mark.parametrize("path", DOCUMENTS, ids=label)
def test_references_exist_and_no_personal_path_is_needed(path):
    text = path.read_text(encoding="utf-8")
    for target in re.findall(r"\]\((?!https?://|#)([^)#\s]+)", text):
        assert (path.parent / target).exists(), target
    for file in re.findall(r"\bexamples/[\w/]+\.json", text):
        assert (ROOT / file).is_file(), file
    assert not re.search(r"/home/|/Users/|[A-Z]:\\", text)


@pytest.mark.parametrize("path", DOCUMENTS, ids=label)
def test_documented_commands_work(path, monkeypatch, capsys, tmp_path):
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    (tmp_path / "scratch").mkdir()
    monkeypatch.chdir(tmp_path)  # some commands write files
    blocks = re.findall(r"```bash\n(.*?)```", path.read_text(encoding="utf-8"), re.DOTALL)
    lines = "".join(blocks).replace("\\\n", " ").splitlines()
    assert any("perturbseq_agent.cli " in line for line in lines) or path.parts[-4] == ".claude"
    for line in lines:
        if "make_demo_dataset.py " in line:
            make_demo_dataset.write(tmp_path / line.split("make_demo_dataset.py ", 1)[1])
        if "perturbseq_agent.cli " not in line:
            continue
        command = line.split("perturbseq_agent.cli ", 1)[1]
        assert cli.main(shlex.split(command)) == 0, command
        assert capsys.readouterr().out
