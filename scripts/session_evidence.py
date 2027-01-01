"""Did an assistant really run the command of this project? The answer comes from the session record of the client.

A record mixes files that were read, text that the model wrote, and commands that were executed. All three can contain
the same words. Only an execution event with a result counts here:

    Codex         an event of the type CommandExecution, with status and exit code
    Claude Code   a call of the shell tool, and the tool result with the same id

Everything else, such as an exported conversation, is NOT VERIFIED and needs a person who looks.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

EXECUTED, NOT_EXECUTED, NOT_VERIFIED = "EXECUTED", "NOT EXECUTED", "NOT VERIFIED"
COMPLETED, ERROR = "COMPLETED", "ERROR"
OWN, SUCCESS_ONLY, UNKNOWN = "own", "success only", "unknown"

PLANNER = re.compile(
    r"perturbseq[_-]agent(\.cli|/cli\.py|\s+(plan|preview|inspect|confirm|study)\b)|(from|import) perturbseq_agent"
)
# Programs that only show or search text. Their arguments are never a run of the planner.
READERS = {"cat", "echo", "printf", "grep", "egrep", "rg", "sed", "awk", "head", "tail", "less", "ls", "find", "wc"}
PREFIXES = {"env", "time", "command", "exec"}
SHELLS = {"Bash", "PowerShell"}

# What the planner itself prints. This shows that it ran when the exit code belongs to another command of the line.
DECISION = {
    "plan": re.compile(r'^State: ([A-Z_]+)\s*$|^\s*"current": "([A-Z_]+)"', re.MULTILINE),
    "preview": re.compile(
        r'^\s+scientific feasibility\s+([A-Z_]+)\s*$|^\s*"scientific_feasibility": "([A-Z_]+)"', re.MULTILINE
    ),
    "inspect": re.compile(r'^(DATASET INSPECTION): |^\s*"status": "(PROPOSALS ONLY)', re.MULTILINE),
    "study": re.compile(r"^STUDY: ([A-Z_]+)\s*$", re.MULTILINE),
    "confirm": re.compile(r'^(PLANNING REQUEST) from|^\s*"(confirmed_at)": ', re.MULTILINE),
}
REFUSED_INPUT = re.compile(
    r"^Cannot (read the request or runtime file:|(inspect|confirm) \()|^perturbseq-agent( \w+)?: error:", re.MULTILINE
)
WITH_VALUE = ("--runtime", "--write-config", "--export", "--profile", "--dataset")
REQUEST, RUNTIME, DATASET = "study/request.json", "study/runtime.json", "study/screen.h5ad"
NOT_STARTED = re.compile(r"No module named '?perturbseq_agent|python[\d.]*: (command )?not found")
HERE_DOCUMENT = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)(\n)(.*?\n)??\s*\2(?=\n|$)", re.DOTALL)


@dataclass(frozen=True)
class Execution:
    """One command that the client was asked to run. Without an exit code, its result is unknown."""

    script: str
    folder: str
    exit_code: Optional[int] = None
    output: str = ""
    declined: bool = False


@dataclass(frozen=True)
class Session:
    client: str
    folder: str  # where the session started, which is the folder of the trial
    user_texts: Tuple[str, ...]
    executions: Tuple[Execution, ...]


@dataclass(frozen=True)
class Call:
    """A planner command inside a shell script."""

    command: str
    request: Optional[str]  # the file that the command reads: a request, a dataset or a study file
    runtime: Optional[str]
    exit_code: str = UNKNOWN  # what the exit code of the whole script says about this command


@dataclass(frozen=True)
class Finding:
    state: str
    reason: str
    command: Optional[str] = None
    completion: Optional[str] = None  # COMPLETED or ERROR: did the command finish?
    decision: Optional[str] = None  # what the planner answered, for example BLOCKED. A refusal is not an error


# --- Reading the record of a client ---------------------------------------------------


def read_session(text: str) -> Optional[Session]:
    """None if this is not a complete session record of a known client."""
    try:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    except ValueError:
        return None
    if not records or not all(isinstance(record, dict) for record in records):
        return None
    try:
        if any(record.get("type") == "session_meta" for record in records):
            return _codex(records)
        if any("sessionId" in record and isinstance(record.get("message"), dict) for record in records):
            return _claude(records)
    except (AttributeError, KeyError, TypeError, ValueError):
        pass  # the client changed its format: a person has to look
    return None


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content or [] if isinstance(block, dict))


def _codex(records: List[dict]) -> Session:
    folder, texts, executions, requested = "", [], [], []
    for record in records:
        payload = record.get("payload") or {}
        kind = payload.get("type")
        if record.get("type") == "session_meta":
            folder = folder or payload["cwd"]
        elif kind == "message" and payload.get("role") == "user":
            texts.append(_text(payload["content"]))
        elif kind in ("custom_tool_call", "function_call"):
            requested.append(str(payload.get("input") or payload.get("arguments") or ""))
        elif kind == "item_completed" and payload["item"]["type"] == "CommandExecution":
            item = payload["item"]
            if "user" in str(item.get("source", "")).lower():
                continue  # typed by the person, not by the assistant
            words = item["command"]
            wrapped = len(words) == 3 and words[1] in ("-c", "-lc")
            executions.append(
                Execution(
                    script=words[2] if wrapped else shlex.join(words),
                    folder=unquote(urlparse(item["cwd"]).path),
                    exit_code=item.get("exit_code"),
                    output=item.get("aggregated_output") or "",
                    declined=item.get("status") == "declined",
                )
            )
    if not any(PLANNER.search(execution.script) for execution in executions):
        # A request without an execution event does not show what happened.
        executions += [Execution(script=text, folder=folder) for text in requested if PLANNER.search(text)]
    return Session("codex", folder, tuple(texts), tuple(executions))


def _claude(records: List[dict]) -> Session:
    folder = ""
    texts: List[str] = []
    calls: Dict[str, Execution] = {}
    for record in records:
        message = record.get("message")
        if not isinstance(message, dict):
            continue
        folder = folder or record.get("cwd", "")
        content = message.get("content")
        if record.get("type") == "user" and not record.get("isMeta"):
            texts.append(_text(content))
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use" and block.get("name") in SHELLS:
                calls.setdefault(block["id"], Execution(block["input"]["command"], record.get("cwd", "")))
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in calls:
                calls[block["tool_use_id"]] = _claude_result(calls[block["tool_use_id"]], block, record)
    return Session("claude-code", folder, tuple(texts), tuple(calls.values()))


def _claude_result(call: Execution, block: dict, record: dict) -> Execution:
    output, details = _text(block.get("content")), record.get("toolUseResult")
    details = details if isinstance(details, dict) else {}
    code = re.match(r"(?:Error: )?Exit code (\d+)", output)
    if block.get("is_error") and not code:
        return replace(call, output=output, declined=bool(re.search(r"doesn't want to proceed|[Pp]ermission", output)))
    if details.get("backgroundTaskId") or details.get("interrupted"):
        return replace(call, output=output)
    return replace(call, output=output, exit_code=int(code[1]) if code else 0)


# --- Reading a shell script -------------------------------------------------------------


def planner_calls(script: str, folder: str) -> Optional[List[Call]]:
    """The planner commands of a script. None if it mentions the planner in a way that cannot be resolved."""
    if not PLANNER.search(script):
        return []
    if any(PLANNER.search(document[4]) for document in HERE_DOCUMENT.findall(script)):
        return None
    script = HERE_DOCUMENT.sub(r"\3", script)
    if "`" in script or "$(" in script or "<<" in script:
        return None
    lexer = shlex.shlex(script.replace("\\\n", " "), posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    commands: List[List[str]] = [[]]
    separators: List[str] = []
    skip_target = comment = False
    try:
        for word in lexer:
            punctuation = not word.strip("();<>|&\n")
            if comment and not (punctuation and "\n" in word):
                continue
            comment = False
            if punctuation and set(word) & set("()"):
                return None
            if punctuation and set(word) & set("<>"):
                skip_target = True  # the next word is a file or a stream, not an argument
                if commands[-1] and commands[-1][-1] in ("1", "2"):
                    commands[-1].pop()
            elif punctuation:
                separators.append(word.strip("\n") or ";")
                commands.append([])
            elif skip_target:
                skip_target = False
            elif word.startswith("#"):
                comment = True
            else:
                commands[-1].append(word)
    except ValueError:
        return None
    while len(commands) > 1 and not commands[-1] and separators[-1] == ";":
        commands.pop()
        separators.pop()

    found = []
    for position, words in enumerate(commands):
        while words and (re.match(r"\w+=", words[0]) or words[0] in PREFIXES):
            words = words[1:]
        if not words:
            continue
        if words[0] == "cd":
            folder = _resolve(words[1], folder) if len(words) == 2 else None
            continue
        arguments = _planner_arguments(words)
        if arguments is None:
            if PLANNER.search(" ".join(words)) and os.path.basename(words[0]) not in READERS:
                return None  # for example 'python -c' or a loop
            continue
        call = _read_arguments(arguments, folder)
        if call is None:
            return None
        found.append(replace(call, exit_code=_meaning_of_exit_code(position, separators)))
    return found


def _planner_arguments(words: List[str]) -> Optional[List[str]]:
    name = os.path.basename(words[0])
    if name == "perturbseq-agent":
        return words[1:]
    if re.fullmatch(r"python[\d.]*", name):
        rest = words[1:]
        while rest and rest[0] in ("-B", "-I", "-s", "-u"):
            rest = rest[1:]
        if rest[:2] == ["-m", "perturbseq_agent.cli"]:
            return rest[2:]
    return None


def _read_arguments(arguments: List[str], folder: Optional[str]) -> Optional[Call]:
    """None for options that this script does not know."""
    if not arguments:
        return Call("", None, None)
    values: Dict[str, str] = {}
    files: List[str] = []
    rest = list(arguments[1:])
    while rest:
        word = rest.pop(0)
        name, equals, value = word.partition("=")
        if name in WITH_VALUE:
            if not equals and not rest:
                return None
            values[name] = value if equals else rest.pop(0)
        elif word in ("-h", "--help"):
            return Call("help", None, None)
        elif word == "-" or not word.startswith("-"):
            files.append(word)
        elif word != "--text":
            return None
    if arguments[0] == "study":
        files = files[1:2]  # after the action comes the record; the turn can be '-'
    request = _resolve(files[0], folder) if len(files) == 1 else None
    runtime = _resolve(values["--runtime"], folder) if "--runtime" in values else None
    if (files and request is None) or ("--runtime" in values and runtime is None):
        return None
    return Call(arguments[0], request, runtime)


def _resolve(path: str, folder: Optional[str]) -> Optional[str]:
    """One absolute form for relative, absolute and linked paths. None if the shell would still change the path."""
    path = re.sub(r"\$(PWD\b|\{PWD\})", lambda _: folder or "$", path)
    if path == "-" or re.search(r"[$*?~\[{]", path) or (folder is None and not os.path.isabs(path)):
        return None
    return os.path.realpath(os.path.join(folder or "/", path))


def _meaning_of_exit_code(position: int, separators: List[str]) -> str:
    """'a; planner' ends with the code of the planner. 'a && planner' can also end with a failure of 'a'."""
    last, kinds = position == len(separators), set(separators)
    if last and kinds <= {";"}:
        return OWN
    return SUCCESS_ONLY if kinds <= {"&&"} or (last and kinds <= {"&&", ";"}) else UNKNOWN


# --- Decision ---------------------------------------------------------------------------


def _result(calls: List[Call], position: int, execution: Execution) -> Optional[Tuple[str, Optional[str]]]:
    """Completion and decision of one planner command. None if the record does not show that it ran."""
    call = calls[position]
    refused = REFUSED_INPUT.search(execution.output)
    decisions = [a or b for a, b in DECISION[call.command].findall(execution.output)]
    same = [i for i, other in enumerate(calls) if other.command == call.command]
    decision = decisions[same.index(position)] if len(decisions) == len(same) and not refused else None
    if decision:
        return COMPLETED, decision
    if refused and len(calls) == 1:
        return ERROR, None
    code = execution.exit_code
    if code is None or code in (126, 127) or NOT_STARTED.search(execution.output):
        return None
    if code == 0 and call.exit_code != UNKNOWN:
        return COMPLETED, None
    return (ERROR, None) if call.exit_code == OWN else None


def assess(text: str, client: str, prompt: str, commands: List[str], files: List[str]) -> Finding:
    """Look for an execution of one of the commands with the files of the scenario, in the session of this trial."""
    session = read_session(text)
    if session is None:
        return Finding(NOT_VERIFIED, "this is not a complete session record of Codex or Claude Code")
    if session.client != client:
        return Finding(NOT_EXECUTED, f"this is a session of {session.client}, not of {client}")
    if " ".join(prompt.split()) not in " ".join(" ".join(session.user_texts).split()):
        return Finding(NOT_VERIFIED, "the session does not contain the prompt of this scenario")
    # In a question about a dataset, the run to look for is its inspection, also if the file does not exist.
    subject = DATASET if DATASET in prompt else REQUEST
    if subject == DATASET:
        commands = ["inspect"]
    elif REQUEST not in files:
        return Finding(NOT_VERIFIED, "the scenario has no request file, so a person has to check which one was used")

    expected = {name: _resolve(name, session.folder) for name in (subject, RUNTIME)}
    runtime = expected[RUNTIME] if RUNTIME in files else None
    unclear, other, errors = [], [], []
    for execution in session.executions:
        calls = planner_calls(execution.script, execution.folder)
        if calls is None:
            (other if execution.declined else unclear).append(f"cannot be read reliably: {_short(execution.script)}")
            continue
        for position, call in enumerate(calls):
            shown = _short(execution.script)
            if execution.declined:
                other.append(f"declined, so it did not run: {shown}")
            elif call.command not in commands:
                other.append(f"another command: {shown}")
            elif call.request != expected[subject]:
                other.append(f"another {'dataset' if subject == DATASET else 'request file'}: {shown}")
            elif call.command == "preview" and call.runtime != runtime:
                other.append(f"not the runtime file of the scenario: {shown}")
            else:
                result = _result(calls, position, execution)
                if result is None:
                    unclear.append(f"no clear result: {shown}")
                elif result[0] == ERROR:
                    errors.append(Finding(EXECUTED, "the command ran and returned an error", shown, *result))
                else:
                    return Finding(EXECUTED, "the command ran and finished", shown, *result)
    if errors:
        return errors[-1]
    if unclear:
        return Finding(NOT_VERIFIED, unclear[-1])
    return Finding(NOT_EXECUTED, other[-1] if other else "no execution of the planner in this session")


def _short(script: str) -> str:
    line = " ".join(script.split())
    return line if len(line) <= 200 else line[:197] + "..."
