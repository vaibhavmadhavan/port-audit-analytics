"""Asking Claude. A stand-in for Claude Code records how it was started, so nothing is sent."""

import json
import stat
import sys

import pytest

from auditpulse import cli
from auditpulse.audit_mcp.server import LOOKUPS
from auditpulse.config import PORT, PRACTICE
from auditpulse.controls import runner
from auditpulse.llm import claude_code
from auditpulse.llm.claude_code import ClaudeError

TOOLS = [f"mcp__auditpulse__{lookup}" for lookup in LOOKUPS]
START = {"type": "system", "subtype": "init", "tools": TOOLS, "claude_code_version": "9.9"}
LOOKUP = {
    "type": "assistant",
    "message": {
        "content": [{"type": "tool_use", "name": TOOLS[2], "input": {"vendor": "tetherby"}}]
    },
}
RESULT = {"type": "result", "subtype": "success", "is_error": False, "result": "An answer.\n"}

STAND_IN = """#!{python}
import json, os, pathlib, sys
started = {{"arguments": sys.argv[1:], "environment": dict(os.environ), "files": os.listdir()}}
pathlib.Path({record!r}).write_text(json.dumps(started))
print({output!r})
"""


@pytest.fixture
def claude(tmp_path, monkeypatch):
    """Put a stand-in on the path that prints these events, and return what it was started with."""
    for name in (*claude_code.KEYS, "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    folder, record = tmp_path / "bin", tmp_path / "started.json"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))

    def install(*events):
        output = "\n".join(
            event if isinstance(event, str) else json.dumps(event) for event in events
        )
        program = folder / "claude"
        program.write_text(
            STAND_IN.format(python=sys.executable, record=str(record), output=output)
        )
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        return lambda: json.loads(record.read_text())

    return install


def option(arguments, name):
    return arguments[arguments.index(name) + 1]


def test_the_session_has_only_the_lookups_and_an_empty_folder(claude, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    started = claude(START, LOOKUP, RESULT)

    answer = claude_code.ask(PRACTICE, "--tools default")

    assert answer.text == "An answer."
    assert answer.lookups == [{"name": "get_vendor", "input": {"vendor": "tetherby"}}]
    assert answer.claude_code == "9.9"
    arguments = started()["arguments"]
    assert option(arguments, "--tools") == ""
    assert option(arguments, "--setting-sources") == ""
    assert option(arguments, "--allowedTools").split(",") == TOOLS
    assert option(arguments, "--permission-mode") == "dontAsk"
    for name in ("--strict-mcp-config", "--no-chrome", "--disable-slash-commands"):
        assert name in arguments
    assert "--no-session-persistence" in arguments
    # The question comes last, after a mark that stops it from being read as an option.
    assert arguments[-2:] == ["--", "--tools default"]
    servers = json.loads(option(arguments, "--mcp-config"))["mcpServers"]
    assert list(servers) == ["auditpulse"]
    assert servers["auditpulse"]["args"][-3:] == ["serve-mcp", "--dataset", "practice"]
    assert started()["files"] == []
    environment = started()["environment"]
    assert environment["CLAUDE_CODE_DISABLE_ARTIFACT"] == "1"
    assert "CLAUDE_CODE_USE_BEDROCK" not in environment


@pytest.mark.parametrize("tools", [[*TOOLS, "Read"], TOOLS[:4], []])
def test_a_session_with_other_tools_is_stopped(claude, tools):
    claude(START | {"tools": tools}, RESULT)

    with pytest.raises(ClaudeError, match="should have only the five lookups"):
        claude_code.ask(PRACTICE, "Anything?")


def test_failures_are_reported(claude):
    claude(START, RESULT | {"is_error": True, "result": "Please run /login"})
    with pytest.raises(ClaudeError, match="Please run /login"):
        claude_code.ask(PRACTICE, "Anything?")
    claude("error: unknown option")
    with pytest.raises(ClaudeError, match="error: unknown option"):
        claude_code.ask(PRACTICE, "Anything?")


@pytest.mark.parametrize("key", claude_code.KEYS)
def test_a_key_that_could_be_billed_stops_it(claude, monkeypatch, key):
    claude(START, RESULT)
    monkeypatch.setenv(key, "secret-value")

    with pytest.raises(ClaudeError, match=f"unset {key}") as problem:
        claude_code.ask(PRACTICE, "Anything?")
    assert "secret-value" not in str(problem.value)


def test_claude_code_must_be_installed(claude):
    with pytest.raises(ClaudeError, match="isn't installed"):
        claude_code.ask(PRACTICE, "Anything?")


def test_the_command_uses_fictional_data_unless_told_otherwise(practice, claude, capsys):
    started = claude(START, RESULT)
    runner.run(practice, lambda text: None)

    assert cli.main(["ask", "Anything?"]) == 0

    printed = capsys.readouterr().out
    assert "This uses the fictional data." in printed
    assert printed.endswith("\nAn answer.\n")
    assert '"practice"]' in option(started()["arguments"], "--mcp-config")


def test_port_questions_say_what_is_sent(practice, claude, capsys):
    started = claude(START, RESULT)
    runner.run(practice, lambda text: None)
    PORT.folder.mkdir()
    PORT.database.symlink_to(practice.database)

    assert cli.main(["ask", "Anything?", "--dataset", "port"]) == 0

    assert "including vendor names, will be sent to Anthropic" in capsys.readouterr().out
    assert '"port"]' in option(started()["arguments"], "--mcp-config")


def test_without_a_question_a_conversation_opens(practice, claude, tmp_path, monkeypatch, capsys):
    started = claude(START, RESULT)
    runner.run(practice, lambda text: None)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))

    assert cli.main(["ask"]) == 0

    arguments = started()["arguments"]
    assert "--print" not in arguments and "--" not in arguments
    assert "--no-chrome" in arguments and option(arguments, "--tools") == ""
    assert started()["files"] == []
    (tmp_path / "auditpulse-conversation" / "CLAUDE.md").write_text("Other instructions")
    assert cli.main(["ask"]) == 1
    assert "should be empty" in capsys.readouterr().err


def test_nothing_starts_before_the_controls_have_run(practice, claude, capsys):
    claude(START, RESULT)

    assert cli.main(["ask", "Anything?"]) == 1
    assert "Use `auditpulse run` first" in capsys.readouterr().err
