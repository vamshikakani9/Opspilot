"""Claude Code PreToolUse hook. Exit 2 blocks the call; stderr is shown to Claude."""
import json
import re
import sys
from pathlib import Path

data = json.load(sys.stdin)
tool, inp = data.get("tool_name", ""), data.get("tool_input", {})


def block(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


if tool in ("Edit", "Write", "MultiEdit"):
    path = inp.get("file_path", "").replace("\\", "/")
    name = path.rsplit("/", 1)[-1]
    if name == ".env":
        block("Blocked: do not edit .env (it holds secrets). Ask the user to change it.")
    # Released prompt versions are immutable: create a new version instead.
    if re.search(r"/backend/prompts/[^/]+/v\d+\.md$", path) and Path(path).exists():
        block("Blocked: released prompt versions are immutable. Create the next version (vN+1.md) "
              "and update backend/prompts/manifest.json.")

if tool == "Bash":
    cmd = inp.get("command", "")
    if re.search(r"drop\s+(database|table)|truncate\s+table|rm\s+-rf\s+[/~.]", cmd, re.I):
        block("Blocked: destructive command. Ask the user to run it themselves if intended.")
    if re.search(r"(cat|type|Get-Content)\s+.*\.env\b", cmd):
        block("Blocked: do not print .env (it holds the API key).")
