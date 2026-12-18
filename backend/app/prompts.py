"""Loads versioned prompt files from backend/prompts/<name>/<version>.md."""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "prompts"
_VAR = re.compile(r"\{\{(\w+)\}\}")


def active_version(name: str) -> str:
    override = os.getenv(f"PROMPT_VERSION_{name.upper()}")
    return override or json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))[name]


def render(name: str, **variables) -> tuple[str, str]:
    """Return (rendered_text, version) for the active version of prompt `name`."""
    version = active_version(name)
    text = (ROOT / name / f"{version}.md").read_text(encoding="utf-8")
    missing = set(_VAR.findall(text)) - variables.keys()
    if missing:
        raise KeyError(f"prompt {name}/{version} missing variables: {sorted(missing)}")
    return _VAR.sub(lambda m: str(variables[m.group(1)]), text), version
