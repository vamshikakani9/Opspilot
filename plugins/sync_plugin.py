"""Copy the project's skills and Claude Code hook scripts into the plugin, so there is one source of truth.

    python plugins/sync_plugin.py           copy .claude/skills and .claude/hooks into plugins/opspilot/
    python plugins/sync_plugin.py --check   change nothing; exit 1 if the plugin is out of date

Canonical files stay in .claude/. Never edit the copies under plugins/opspilot/skills or plugins/opspilot/hooks/*.py.
Commands (plugins/opspilot/commands), hooks.json and plugin.json are written by hand in the plugin and are not synced.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "opspilot"
HOOK_SCRIPTS = ("pre_tool_use.py", "post_tool_use.py")


def pairs() -> list[tuple[Path, Path]]:
    """(source, plugin copy) for every synced file."""
    out = [(src, PLUGIN / "skills" / src.relative_to(ROOT / ".claude" / "skills"))
           for src in sorted((ROOT / ".claude" / "skills").rglob("*")) if src.is_file()]
    out += [(ROOT / ".claude" / "hooks" / name, PLUGIN / "hooks" / name) for name in HOOK_SCRIPTS]
    return out


def stale_extras() -> list[Path]:
    """Files in the plugin's synced folders that no longer exist in .claude/."""
    wanted = {dst for _, dst in pairs()}
    found = [p for p in (PLUGIN / "skills").rglob("*") if p.is_file()] if (PLUGIN / "skills").exists() else []
    return sorted(p for p in found if p not in wanted)


def out_of_date() -> list[str]:
    problems = []
    for src, dst in pairs():
        if not dst.exists():
            problems.append(f"missing: {dst.relative_to(ROOT)}")
        elif src.read_bytes() != dst.read_bytes():
            problems.append(f"differs: {dst.relative_to(ROOT)}")
    problems += [f"extra (no longer in .claude/skills): {p.relative_to(ROOT)}" for p in stale_extras()]
    return problems


def sync() -> None:
    for src, dst in pairs():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    for extra in stale_extras():
        extra.unlink()


if __name__ == "__main__":
    if "--check" in sys.argv:
        issues = out_of_date()
        print("\n".join(issues) if issues else "plugin is in sync")
        sys.exit(1 if issues else 0)
    sync()
    print(f"synced {len(pairs())} files into {PLUGIN.relative_to(ROOT)}")
