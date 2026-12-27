"""Claude Code PreToolUse hook. Exit 2 blocks the call; stderr is shown to Claude."""
import json
import re
import sys
from pathlib import Path

EDIT_TOOLS = ("Edit", "Write", "MultiEdit")
COMMAND_TOOLS = ("Bash", "PowerShell")
SAFE_ENV_SUFFIXES = {"example", "sample", "template"}

# A .env file name: ".env" or ".env.<something>", not glued to a longer word (so "config.env" does not match).
ENV_FILE = re.compile(r"(?<![\w.-])\.env(?:\.[\w.-]+)?(?![\w-])", re.I)
# Commands that read, copy or execute a file's contents.
READERS = re.compile(
    r"\b(cat|type|gc|get-content|head|tail|more|less|sed|awk|grep|rg|select-string|findstr|cp|copy|copy-item|mv|move|"
    r"move-item|xxd|od|base64|strings|nl|tac|bat|python\d*|node|source|curl|certutil|out-string|iex|invoke-expression)\b",
    re.I)
# Commands that print environment variables, where the API key lives while the app runs.
PRINTS_KEY = [re.compile(p, re.I) for p in (
    r"\bprintenv\b",
    r"(?<![\w$./-])env\s*(\||>|;|$)",
    r"\b(get-childitem|gci|dir|ls|child-item)\s+env:",
    r"\$\{?env:\s*anthropic|%anthropic_api_key%|\$\{?anthropic_api_key",
    r"os\.environ\s*(\)|\.items|\.copy|\.values)|dict\(\s*os\.environ|print\(\s*os\.environ",
    r"os\.environ(\.get\(|\[)\s*['\"]anthropic",
    r"\b(echo|print|printf|write-host|write-output|out-string)\b.*anthropic_api_key",
)]


def mentions_secret_env(text: str) -> bool:
    """Tells whether the text names a real .env file; .env.example, .sample and .template are allowed."""
    for m in ENV_FILE.finditer(text):
        name = m.group(0).lower()
        if name != ".env" and name.rsplit(".", 1)[-1] in SAFE_ENV_SUFFIXES:
            continue
        return True
    return False


def without_commit_message(cmd: str) -> str:
    """Removes the message text of a git commit (-m string or heredoc) so words in it are not read as commands.
    A message that runs a substitution ($(...) or backticks) is kept, so it is still inspected."""
    if not re.search(r"\bgit\s+commit\b", cmd):
        return cmd

    def drop(m: re.Match) -> str:
        """Blanks a message unless it contains a command substitution."""
        return m.group(0) if ("$(" in m.group(0) or "`" in m.group(0)) else " "

    cmd = re.sub(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\b", drop, cmd, flags=re.S)
    return re.sub(r"(?:-m|--message)[\s=]*(\"(?:[^\"\\]|\\.)*\"|'[^']*')", drop, cmd, flags=re.S)


def check_command(cmd: str) -> str | None:
    """Returns why a shell command must be blocked (destructive, reads .env, prints the key), else None."""
    if re.search(r"drop\s+(database|table)|truncate\s+table|rm\s+-rf\s+[/~.]", cmd, re.I):
        return "Blocked: destructive command. Ask the user to run it themselves if intended."
    rest = without_commit_message(cmd)
    if mentions_secret_env(rest) and READERS.search(rest):
        return "Blocked: do not read or copy .env (it holds the API key). Ask the user."
    # Checking that a variable exists ('X' in os.environ) does not print it.
    shown = re.sub(r"['\"]\w+['\"]\s+(not\s+)?in\s+(os\.environ)?", "", rest, flags=re.I)
    if any(p.search(shown) for p in PRINTS_KEY):
        return "Blocked: do not print environment variables or the API key. Check config.HAS_API_KEY instead."
    return None


def check(tool: str, inp: dict) -> str | None:
    """Returns the reason a tool call must be blocked, or None to allow it."""
    path = (inp.get("file_path") or inp.get("path") or "").replace("\\", "/")
    name = path.rsplit("/", 1)[-1]
    if tool in EDIT_TOOLS and mentions_secret_env(name):
        return "Blocked: do not edit .env (it holds secrets). Ask the user to change it."
    if tool == "Read" and mentions_secret_env(name):
        return "Blocked: do not read .env (it holds the API key). Ask the user."
    if tool == "Grep":
        if mentions_secret_env(f"{path} {inp.get('glob') or ''}"):
            return "Blocked: do not search .env (it holds the API key)."
        # A repo-wide search for the key could print the .env line, so it needs a glob, a type or a file.
        if (re.search(r"ANTHROPIC|sk-ant|API_KEY", inp.get("pattern") or "", re.I)
                and not inp.get("glob") and not inp.get("type") and not re.search(r"\.\w+$", path)):
            return "Blocked: searching for the API key without a glob, type or file could print .env. Narrow the search."
    if tool in EDIT_TOOLS:
        # Released prompt versions are immutable: create a new version instead.
        if re.search(r"/backend/prompts/[^/]+/v\d+\.md$", path) and Path(path).exists():
            return ("Blocked: released prompt versions are immutable. Create the next version (vN+1.md) "
                    "and update backend/prompts/manifest.json.")
    if tool in COMMAND_TOOLS:
        return check_command(inp.get("command", ""))
    return None


def main() -> None:
    """Reads the tool call from stdin and exits 2 with a reason when it must be blocked."""
    data = json.load(sys.stdin)
    reason = check(data.get("tool_name", ""), data.get("tool_input", {}))
    if reason:
        print(reason, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
