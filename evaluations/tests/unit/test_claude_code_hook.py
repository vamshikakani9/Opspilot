"""The Claude Code PreToolUse hook keeps the API key out of the assistant's context (no database, no network)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "pre_tool_use.py"

_spec = importlib.util.spec_from_file_location("pre_tool_use", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def blocked(tool, **tool_input):
    """True when the hook refuses this tool call."""
    return hook.check(tool, tool_input) is not None


@pytest.mark.parametrize("path", [
    "C:\\Users\\x\\Opspilot\\.env", "C:/Users/x/Opspilot/.env", "./.env", ".env", "backend/.env", ".env.local", ".env.production",
])
def test_the_read_tool_cannot_open_a_secret_env_file(path):
    """Read is refused for .env and its variants."""
    assert blocked("Read", file_path=path)


@pytest.mark.parametrize("path", [".env.example", "C:/x/.env.sample", "config.env", "docs/env.md", "backend/app/config.py"])
def test_the_read_tool_can_open_templates_and_ordinary_files(path):
    """Read stays allowed for .env.example, similar names and normal files."""
    assert not blocked("Read", file_path=path)


@pytest.mark.parametrize("tool", ["Edit", "Write", "MultiEdit"])
def test_editing_a_secret_env_file_is_blocked_but_the_template_is_not(tool):
    """Only the real .env files are protected from edits."""
    assert blocked(tool, file_path="C:/x/.env") and blocked(tool, file_path="/x/.env.local")
    assert not blocked(tool, file_path="C:/x/.env.example")


def test_grep_cannot_target_env_files():
    """A search aimed at .env by path or glob is refused."""
    assert blocked("Grep", pattern="KEY", path="C:/x/.env")
    assert blocked("Grep", pattern="KEY", glob="**/.env*")
    assert blocked("Grep", pattern="x", glob=".env.local")


def test_a_repo_wide_key_search_needs_a_filter():
    """Searching for the key with no glob, type or file could print .env, so it is refused until narrowed."""
    assert blocked("Grep", pattern="ANTHROPIC_API_KEY")
    assert blocked("Grep", pattern="sk-ant-", path="C:/x")
    assert not blocked("Grep", pattern="ANTHROPIC_API_KEY", glob="*.py")
    assert not blocked("Grep", pattern="ANTHROPIC_API_KEY", type="py")
    assert not blocked("Grep", pattern="ANTHROPIC_API_KEY", path="C:/x/backend/app/config.py")
    assert not blocked("Grep", pattern="def triage")


@pytest.mark.parametrize("cmd", [
    "cat .env", "type .env", "Get-Content .env", "gc .\\.env", "head -n 3 .env", "tail backend/.env",
    "grep KEY .env", "sed -n p backend/.env", "Select-String ANTHROPIC .env", "copy .env copy.txt",
    "cp .env /tmp/x", "python -c \"print(open('.env').read())\"", "source .env", "base64 .env", "cat .env.local",
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_shell_commands_that_read_or_copy_env_are_blocked(tool, cmd):
    """Any reader, copier or interpreter pointed at .env is refused, in both shell tools."""
    assert blocked(tool, command=cmd)


@pytest.mark.parametrize("cmd", [
    "printenv", "printenv ANTHROPIC_API_KEY", "env | grep ANTH", "echo $ANTHROPIC_API_KEY", "echo \"$ANTHROPIC_API_KEY\"",
    "Write-Host $env:ANTHROPIC_API_KEY", "$env:ANTHROPIC_API_KEY", "Get-ChildItem Env:", "gci env:", "dir env:",
    "python -c \"import os; print(dict(os.environ))\"", "python -c \"import os; print(os.environ)\"",
    "python -c \"import os; print(os.environ['ANTHROPIC_API_KEY'])\"",
    "python -c \"import os; print(os.environ.get('ANTHROPIC_API_KEY'))\"",
    "python -c \"from app import config; print(config.ANTHROPIC_API_KEY)\"", "echo %ANTHROPIC_API_KEY%",
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_shell_commands_that_print_the_key_are_blocked(tool, cmd):
    """Dumping the environment or printing the key variable is refused."""
    assert blocked(tool, command=cmd)


@pytest.mark.parametrize("cmd", [
    "ls -la .env", "Test-Path .env", "git check-ignore .env", "cat .env.example", "Get-Content .env.sample",
    "git commit -m \"Explain how .env is loaded\"", "git commit -q -F - <<'EOF'\nIgnore the key line in .env\nEOF",
    "git commit -m \"Docs: users copy the sample and never cat their .env\"",
    "python -c \"from app import config; print(config.HAS_API_KEY, 'ANTHROPIC_API_KEY' in os.environ)\"",
    "python -m venv .venv", ".venv/Scripts/python.exe -m ruff check backend", "pytest -q", "git status --short",
    "python -c \"import os; print('ANTHROPIC_API_KEY' in os.environ)\"", "python -m pip install -r backend/requirements.txt",
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_ordinary_commands_are_not_blocked(tool, cmd):
    """Metadata checks, templates, commit messages that mention .env and everyday commands still work."""
    assert not blocked(tool, command=cmd)
    described = "git commit -m \"Block printenv, Get-ChildItem Env: and echo of the key variable\" && git status"
    assert not blocked(tool, command=described)
    assert blocked(tool, command=described + "; printenv")


def test_a_commit_message_cannot_smuggle_a_file_read():
    """A command substitution inside git commit is still inspected, and so is anything chained around the commit."""
    assert blocked("Bash", command="git commit -m \"$(cat .env)\"")
    assert blocked("Bash", command="git commit -m \"ok\"; cat .env")
    assert blocked("Bash", command="git commit -q -F - <<'EOF'\nnotes\nEOF\ncat .env")
    assert blocked("Bash", command="git commit -m \"`type .env`\"")


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_a_chained_commit_with_words_about_env_in_its_message_is_allowed(tool):
    """Only the message text is ignored, so cd && git add && git commit with a heredoc about .env still works."""
    cmd = ("cd C:/repo && git add a.py && git commit -q -F - <<'EOF'\nBlocked: reading, searching, copying .env; "
           "glob, type or file\nEOF\ngit log --oneline | head -1")
    assert not blocked(tool, command=cmd)


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_destructive_commands_are_still_blocked(tool):
    """The original destructive-command rule applies to both shell tools."""
    assert blocked(tool, command="sqlcmd -Q \"DROP TABLE tickets\"")
    assert blocked(tool, command="rm -rf /")


def test_released_prompt_versions_stay_immutable():
    """Editing an existing prompt version is refused; a new version file is allowed."""
    existing = ROOT / "backend" / "prompts" / "triage" / "v1.md"
    assert existing.exists() and blocked("Write", file_path=str(existing))
    assert not blocked("Write", file_path=str(ROOT / "backend" / "prompts" / "triage" / "v99.md"))


def _run_hook(payload):
    """Runs the hook script the way Claude Code does and returns its exit code and stderr."""
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True)
    return done.returncode, done.stderr


def test_the_script_exits_2_with_a_reason_when_blocking_and_0_otherwise():
    """End to end through stdin: exit code 2 and a message to Claude for .env, 0 for a template."""
    code, err = _run_hook({"tool_name": "Read", "tool_input": {"file_path": "C:/x/.env"}})
    assert code == 2 and ".env" in err
    assert _run_hook({"tool_name": "Read", "tool_input": {"file_path": "C:/x/.env.example"}})[0] == 0
    assert _run_hook({"tool_name": "PowerShell", "tool_input": {"command": "Get-Content .env"}})[0] == 2
    assert _run_hook({"tool_name": "Glob", "tool_input": {"pattern": "**/*.py"}})[0] == 0


def test_settings_wire_the_hook_to_every_tool_that_can_reach_the_key_and_deny_reads():
    """settings.json and the plugin's hooks.json both match Read, Grep, PowerShell and Bash, and settings deny reading .env."""
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    plugin = json.loads((ROOT / "plugins" / "opspilot" / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    for config in (settings, plugin):
        matcher = config["hooks"]["PreToolUse"][0]["matcher"].split("|")
        assert {"Edit", "Write", "MultiEdit", "Bash", "PowerShell", "Read", "Grep"} <= set(matcher)
    assert {"Read(./.env)", "Read(./.env.local)"} <= set(settings["permissions"]["deny"])
    assert not any("example" in rule for rule in settings["permissions"]["deny"])
