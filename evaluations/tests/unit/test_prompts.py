import json

import pytest

from app import prompts


def test_render_fills_variables_and_reports_version():
    text, version = prompts.render("triage", subject="Refund please", body="It broke")
    assert "Refund please" in text and "It broke" in text
    assert "{{" not in text
    assert version == prompts.active_version("triage")


def test_missing_variable_raises():
    with pytest.raises(KeyError):
        prompts.render("triage", subject="only subject")


def test_env_override_selects_version(monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION_TRIAGE", "v999")
    with pytest.raises(FileNotFoundError):
        prompts.render("triage", subject="s", body="b")


def test_manifest_points_at_existing_files():
    manifest = json.loads((prompts.ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest) >= {"triage", "draft_system", "draft_user", "analytics_system"}
    for name, version in manifest.items():
        assert (prompts.ROOT / name / f"{version}.md").exists(), f"{name}/{version}.md missing"


def test_every_version_file_is_nonempty():
    for f in prompts.ROOT.glob("*/v*.md"):
        assert f.read_text(encoding="utf-8").strip(), f"{f} is empty"
