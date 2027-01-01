"""Ask Claude about one dataset, in a Claude Code session that has only the five lookups.

The session runs in an empty folder, without files, commands, the web or publishing. Otherwise
Claude could read the answer key or the database directly.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from auditpulse.audit_mcp.server import LOOKUPS, NAME
from auditpulse.config import Dataset

MODEL = "claude-opus-5-6"
EFFORT = "medium"
TOOLS = tuple(f"mcp__{NAME}__{lookup}" for lookup in LOOKUPS)
SYSTEM_PROMPT = (
    "You answer an auditor's questions about payments. Use the auditpulse lookups and follow the "
    "instructions that come with them."
)

# With either of these set, Claude Code could bill an API account instead of using your plan.
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# Other Claude settings are dropped, so that the session is the same wherever it starts.
KEPT = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN")
SETTINGS = {
    "CLAUDE_CODE_DISABLE_ARTIFACT": "1",  # --strict-mcp-config doesn't cover publishing
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",  # telemetry, error reports and feedback
}


class ClaudeError(Exception):
    """Claude couldn't be asked, or its session wasn't locked down."""


@dataclass
class Answer:
    text: str = ""
    lookups: list[dict] = field(default_factory=list)  # each lookup that Claude used
    claude_code: str = ""  # version


def ask(dataset: Dataset, question: str) -> Answer:
    """Ask one question in a session of its own, which isn't saved."""
    single = ["--print", "--no-session-persistence", "--output-format", "stream-json", "--verbose"]
    answer, problem = Answer(), "Claude Code stopped without an answer."
    with (
        tempfile.TemporaryDirectory(prefix="auditpulse-") as folder,
        subprocess.Popen(
            [*command(dataset), *single, "--", question],
            cwd=folder,
            env=environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
        ) as session,
    ):
        for line in session.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                problem = line.strip() or problem
                continue
            try:
                result = read_event(event, answer)
            except ClaudeError:
                session.kill()
                raise
            if result:
                return answer
    raise ClaudeError(problem)


def read_event(event: dict, answer: Answer) -> bool:
    """Add what the event says to the answer, and return whether the answer is finished."""
    match event.get("type"), event.get("subtype"):
        case "system", "init":
            if set(event["tools"]) != set(TOOLS):
                raise ClaudeError(
                    "The session should have only the five lookups, but has: "
                    f"{', '.join(event['tools']) or 'no tools'}."
                )
            answer.claude_code = event.get("claude_code_version", "")
        case "assistant", _:
            answer.lookups += [
                {"name": block["name"].removeprefix(f"mcp__{NAME}__"), "input": block["input"]}
                for block in event["message"]["content"]
                if block["type"] == "tool_use"
            ]
        case "result", _:
            if event["is_error"]:
                raise ClaudeError(event.get("result") or f"Claude stopped: {event['subtype']}.")
            answer.text = event["result"].strip()
            return True
    return False


def talk(dataset: Dataset) -> int:
    """Open a conversation in the terminal. Claude Code saves it as it does any other.

    Claude Code asks once whether you trust a folder, so the empty folder is the same every time.
    """
    folder = Path(tempfile.gettempdir()) / "auditpulse-conversation"
    folder.mkdir(mode=0o700, exist_ok=True)
    if any(folder.iterdir()):
        raise ClaudeError(f"{folder} should be empty. Move what is in it first.")
    return subprocess.call(command(dataset), cwd=folder, env=environment())


def command(dataset: Dataset) -> list[str]:
    """Return the command that starts Claude Code with the lookups and nothing else."""
    program = shutil.which("claude")
    if program is None:
        raise ClaudeError("Claude Code isn't installed. See https://code.claude.com/docs.")
    server = {
        "command": sys.executable,
        "args": ["-m", "auditpulse", "serve-mcp", "--dataset", dataset.name],
    }
    return [
        program,
        *("--tools", ""),
        "--strict-mcp-config",
        *("--mcp-config", json.dumps({"mcpServers": {NAME: server}})),
        "--no-chrome",  # an open conversation would get the browser's tools too
        *("--allowedTools", ",".join(TOOLS)),
        *("--permission-mode", "dontAsk"),  # refuse every tool that isn't in the line above
        *("--setting-sources", ""),
        "--disable-slash-commands",
        *("--system-prompt", SYSTEM_PROMPT),
        *("--model", MODEL),
        *("--effort", EFFORT),
    ]


def environment() -> dict[str, str]:
    """Return the session's environment, or stop if it holds a key that could be billed."""
    for key in KEYS:
        if os.environ.get(key):
            raise ClaudeError(
                f"{key} is set, so Claude Code could bill an API account instead of using your "
                f"Claude plan. Run `unset {key}` first."
            )
    kept = {
        name: value
        for name, value in os.environ.items()
        if name in KEPT or not name.startswith(("CLAUDE", "ANTHROPIC"))
    }
    return kept | SETTINGS
