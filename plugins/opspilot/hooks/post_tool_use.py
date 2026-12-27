"""Claude Code PostToolUse hook. Exit 2 feeds stderr back to Claude as a problem to fix."""
import json
import os
import subprocess
import sys
from pathlib import Path

data = json.load(sys.stdin)
if data.get("tool_name") not in ("Edit", "Write", "MultiEdit"):
    sys.exit(0)
path = data.get("tool_input", {}).get("file_path", "")
# The project root: set by Claude Code for hooks, which also covers this file running from a plugin directory.
root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])

if path.endswith(".py"):
    r = subprocess.run([sys.executable, "-m", "py_compile", path], capture_output=True, text=True)
    if r.returncode:
        print(f"Syntax error after edit:\n{r.stderr}", file=sys.stderr)
        sys.exit(2)

if path.replace("\\", "/").endswith("backend/prompts/manifest.json"):
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [f"{n}/{v}.md" for n, v in manifest.items() if not (root / "backend/prompts" / n / f"{v}.md").exists()]
    if missing:
        print(f"manifest.json points at missing prompt files: {missing}", file=sys.stderr)
        sys.exit(2)
