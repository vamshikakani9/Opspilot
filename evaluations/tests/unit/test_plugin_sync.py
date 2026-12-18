"""The plugin must stay a faithful copy of the project's skills and hooks (no database, no network)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "opspilot"

_spec = importlib.util.spec_from_file_location("sync_plugin", ROOT / "plugins" / "sync_plugin.py")
sync_plugin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_plugin)


def test_plugin_copies_match_the_project_files():
    assert sync_plugin.out_of_date() == [], "run: python plugins/sync_plugin.py"


def test_every_project_skill_is_packaged():
    project = {p.parent.name for p in (ROOT / ".claude" / "skills").glob("*/SKILL.md")}
    packaged = {p.parent.name for p in (PLUGIN / "skills").glob("*/SKILL.md")}
    assert project == packaged and project, "skills differ between .claude/skills and the plugin"


def test_manifest_is_valid_and_names_match_the_marketplace():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "opspilot" and manifest["version"]
    assert [p["name"] for p in market["plugins"]] == [manifest["name"]]
    assert (ROOT / market["plugins"][0]["source"]).resolve() == PLUGIN.resolve()


def test_hooks_json_points_at_scripts_that_exist():
    cfg = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    commands = [h["command"] for groups in cfg["hooks"].values() for g in groups for h in g["hooks"]]
    assert commands, "no hook commands registered"
    for command in commands:
        assert "${CLAUDE_PLUGIN_ROOT}" in command, "hook paths must be relative to the plugin, not the machine"
        script = command.split("${CLAUDE_PLUGIN_ROOT}/", 1)[1].rstrip('"')
        assert (PLUGIN / script).is_file(), script


def test_commands_have_a_description():
    commands = list((PLUGIN / "commands").glob("*.md"))
    assert {p.stem for p in commands} >= {"check", "health", "safety-audit"}
    for p in commands:
        text = p.read_text(encoding="utf-8")
        assert text.startswith("---\n") and "\ndescription:" in text.split("---", 2)[1], p.name


def test_the_post_hook_finds_the_project_from_the_environment_not_its_own_location():
    # copied into a plugin directory, __file__ no longer points inside the repo
    assert "CLAUDE_PROJECT_DIR" in (ROOT / ".claude" / "hooks" / "post_tool_use.py").read_text(encoding="utf-8")
