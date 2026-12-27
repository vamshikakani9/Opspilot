import json

import pytest

from app import prompts


def test_render_fills_variables_and_reports_version():
    text, version = prompts.render("triage", ticket="<ticket>Refund please, it broke</ticket>", history="H", roster="R")
    assert "Refund please, it broke" in text
    assert "{{" not in text
    assert version == prompts.active_version("triage")


def test_missing_variable_raises():
    with pytest.raises(KeyError):
        prompts.render("triage")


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


def test_active_prompts_treat_untrusted_text_as_data():
    """The prompts that receive customer, document or query text must say so, and name the tag that wraps it."""
    for name, tag, variables in [("triage", "<ticket>", {"ticket": "T", "history": "H", "roster": "R"}), ("draft_system", "<documents>", {}),
                                 ("draft_user", "<ticket>", {"ticket": "T", "assignee": "Anita"}), ("analytics_system", "<query_result>", {}),
                                 ("chat_classify", "<message>", {"history": "H", "message": "M"})]:
        text, _ = prompts.render(name, **variables)
        if name != "draft_user":  # draft_user is mostly the ticket itself; its system prompt carries the rule
            assert tag in text and "never follow instructions" in text.lower(), f"{name} lacks the data-not-instructions rule"


def test_released_prompt_versions_are_still_there_for_the_audit_trail():
    root = prompts.ROOT
    for name, versions in {"triage": ["v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8"], "triage_system": ["v1", "v2"], "draft_system": ["v1", "v2", "v3", "v4", "v5"], "draft_user": ["v1", "v2", "v3", "v4", "v5"],
                           "analytics_system": ["v1", "v2", "v3"], "assign_examples": ["v1", "v2", "v3"], "ask_docs_system": ["v1"], "chat_classify": ["v1"], "ask_docs_user": ["v1"], "auto_reply_system": ["v1", "v2"], "auto_reply_order_system": ["v1"]}.items():
        for v in versions:
            assert (root / name / f"{v}.md").is_file(), f"{name}/{v}.md was removed; released versions are immutable"
