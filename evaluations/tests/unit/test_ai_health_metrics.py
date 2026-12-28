"""AI Health metric calculations on seeded in-memory rows (no database): every metric, empty data, division by zero, NULL original drafts, lights and groups."""
import json
from datetime import datetime, timedelta

import pytest

from app import ai_health as h
from app import ai_health_config as cfg

A = datetime(2027, 3, 10, 0, 0)
B = A + timedelta(days=1)
NOON = A + timedelta(hours=12)


def data(**rows) -> dict:
    """Builds the loaded-rows dict with every source empty except the ones given."""
    d = {k: [] for k in ("usage", "audit", "drafts", "replies", "tickets", "blocked", "chat", "sessions", "photos")}
    d["since"] = None
    d.update(rows)
    return d


def usage(feature="draft", cost=0.01, ms=2000, status="ok", inp=100, read=0, create=0, ticket=None, chat=None, at=NOON, error=None):
    """One api_usage row."""
    return {"at": at, "feature": feature, "cost_usd": cost, "latency_ms": ms, "status": status, "input_tokens": inp, "cache_read_tokens": read,
            "cache_creation_tokens": create, "ticket_id": ticket, "chat_session_id": chat, "error": error}


def reply(rid=1, status="sent", draft="Hello there", orig="Hello there", source=None, fixed=False, ticket=5, at=NOON):
    """One replies row as the page loads it."""
    return {"id": rid, "ticket_id": ticket, "status": status, "source": source, "fixed": fixed, "draft": draft, "ai_original_draft": orig, "created_at": at, "at": at}


def audit(action, detail="", outcome="", ticket=None, at=NOON):
    """One audit_log row."""
    return {"id": 1, "at": at, "action": action, "detail": detail, "outcome": outcome, "ticket_id": ticket}


# ------------------------------------------------------------------ helpers
def test_rate_never_divides_by_zero_and_rounds_to_one_decimal():
    """No cases gives None, not an error or 0 percent."""
    assert h.rate(0, 0) is None and h.rate(1, 3) == 33.3 and h.rate(2, 9) == 22.2 and h.rate(9, 9) == 100.0


@pytest.mark.parametrize("key, value, sample, expected", [
    ("reviewer_hold_rate", 10, 20, "green"), ("reviewer_hold_rate", 15, 20, "green"), ("reviewer_hold_rate", 15.1, 20, "amber"),
    ("reviewer_hold_rate", 25, 20, "amber"), ("reviewer_hold_rate", 25.1, 20, "red"),
    ("edit_rate", 40, 12, "green"), ("edit_rate", 41, 12, "amber"), ("edit_rate", 61, 12, "red"),
    ("ai_resolved_rate", 50, 30, "green"), ("ai_resolved_rate", 19, 30, "amber"), ("ai_resolved_rate", 4, 30, "red"),
    ("reviewer_hold_rate", 90, 9, "grey"), ("reviewer_hold_rate", 0, 9, "grey"), ("reviewer_hold_rate", None, 50, "grey"),
    ("cache_hit_rate", 3, 50, "info"), ("guardrails", 7, 50, "info"),
])
def test_the_light_follows_the_thresholds_and_is_grey_below_the_minimum_sample(key, value, sample, expected):
    """Edges stay in the better colour; fewer than MIN_SAMPLE cases is always grey, even for a terrible number; tiles with no target are info."""
    assert cfg.MIN_SAMPLE == 10
    assert h.light(key, value, sample) == expected


def test_the_minimum_sample_comes_from_the_config_file(monkeypatch):
    """Changing MIN_SAMPLE in ai_health_config changes when lights appear."""
    monkeypatch.setattr(cfg, "MIN_SAMPLE", 3)
    assert h.light("reviewer_hold_rate", 90, 3) == "red" and h.light("reviewer_hold_rate", 90, 2) == "grey"


def test_every_threshold_has_a_direction_and_sensible_edges():
    """Lower-is-better edges rise, higher-is-better edges fall, and an info tile has neither."""
    for key, t in cfg.THRESHOLDS.items():
        assert t["direction"] in ("lower", "higher") and t["label"] and t["what"] and t["group"] in ("Quality", "Efficiency", "Safety")
        if t["amber"] is not None:
            assert (t["amber"] < t["red"]) if t["direction"] == "lower" else (t["amber"] > t["red"]), key
        else:
            assert t["red"] is None, key


def test_versions_are_read_from_stored_prompt_strings_and_unknown_when_missing():
    """The version of one named prompt is found even next to similar names; no record means unknown."""
    s = "reviewer_photo_system:v1,reviewer_photo_user:v1"
    assert h.version_of(s, "reviewer_photo_system") == "v1" and h.version_of(s, "reviewer_system") == "unknown"
    assert h.version_of("draft_system:v5,draft_user:v4", "draft_user") == "v4" and h.version_of(None, "x") == "unknown" and h.version_of("", "x") == "unknown"


def test_percentile_and_similarity_basics():
    """Nearest-rank percentile on 1..20 and a text similarity of 1 for equal and below 1 for edited text; empty and None are safe."""
    assert h.percentile(list(range(1, 21)), 95) == 19 and h.percentile([5], 95) == 5 and h.percentile([], 95) is None
    assert h.similarity("a b c", " a b c ") == 1 and 0 < h.similarity("Hello there", "Hello, dear customer") < 1 and h.similarity(None, "x") == 0


def test_windows_are_utc_days_with_a_previous_period_of_the_same_length():
    """Today is the UTC day so far; 7d is seven calendar days including today; each has an equal previous period."""
    now = datetime(2027, 3, 10, 15, 30)
    t, w7, w30 = h.window("today", now), h.window("7d", now), h.window("30d", now)
    assert t["start"] == datetime(2027, 3, 10) and t["prev_start"] == datetime(2027, 3, 9) and t["end"] == now
    assert w7["start"] == datetime(2027, 3, 4) and w7["prev_start"] == datetime(2027, 2, 25)
    assert (w30["start"] - w30["prev_start"]).days == 30 and w30["days"] == 30
    with pytest.raises(ValueError):
        h.window("year", now)


def test_reasons_are_grouped_with_other_always_visible():
    """Hold reasons land in their group by wording; anything unmatched is Other and is listed even when small."""
    assert h.group_reason("The reply states hours that are not in the document.", cfg.HOLD_GROUPS) == "A fact is not in the sources"
    assert h.group_reason("It promises a refund.", cfg.HOLD_GROUPS) == "Promise or offer" or h.group_reason("It promises a refund.", cfg.HOLD_GROUPS) == "Promise, offer or money"
    assert h.group_reason("the reviewer could not check this reply (timeout)", cfg.HOLD_GROUPS) == "Reviewer could not check"
    assert h.group_reason("Zebra.", cfg.HOLD_GROUPS) == "Other"
    top = h.top_reasons(["Zebra."] + ["promises a refund"] * 3 + ["hours not in the document"] * 2, cfg.HOLD_GROUPS, limit=2)
    assert [r["reason"] for r in top][:2] == ["Promise, offer or money", "A fact is not in the sources"] and top[-1] == {"reason": "Other", "count": 1, "share": 16.7}
    assert h.top_reasons([], cfg.HOLD_GROUPS) == []
    assert h.group_reason("daily_cap: The customer reached today's limit", cfg.HANDOFF_GROUPS) == "Daily limit or cost cap"
    assert h.group_reason("AI auto-reply is switched off", cfg.HANDOFF_GROUPS) == "AI auto-reply switched off"


REAL_HOLDS = [
    ("The reply is accurate and promises nothing, but its wording is choppy and repetitive.", "Tone or sign-off"),
    ("The reply is accurate and makes no promise, though it reads as robotic and awkward.", "Tone or sign-off"),
    ("The reply never says what the customer should do next.", "Does not answer the question"),
    ("It explains the policy but does not tell the customer the next step.", "Does not answer the question"),
    ("The reply gives a specific delivery date, which counts as a date promise, and adds a UI line that is not in the sources.", "Promise, offer or money"),
    ("The reply gives a specific delivery date to the customer, which counts as a date promise even though it comes from the order record, and it adds an unsupported line about buttons below the reply.", "Promise, offer or money"),
    ("It does not promise a refund and gives no guarantee, but states opening hours that are not in the document.", "A fact is not in the sources"),
    ("The reply promises a refund the documents do not allow.", "Promise, offer or money"),
    ("The reviewer could not check this reply (timeout).", "Reviewer could not check"),
]


@pytest.mark.parametrize(("reason", "group"), REAL_HOLDS)
def test_real_hold_reasons_land_in_the_right_group_including_negations(reason, group):
    """Negated promises are not promises; tone words and 'next step' wording have their own groups; date promises are promises."""
    assert h.group_reason(reason, cfg.HOLD_GROUPS) == group


# ------------------------------------------------------------------ the metrics
def test_empty_data_gives_no_values_and_no_errors_for_every_metric():
    """Nothing loaded: every value is None (not 0 and not a crash), every sample is 0, every light is grey."""
    m = h.compute(data(), A, B, 1)
    assert set(m) == set(cfg.THRESHOLDS)
    for key, v in m.items():
        if key == "guardrails":
            assert v["value"] == 0
        else:
            assert v["value"] is None, key
        assert v["sample"] == 0 and h.light(key, v["value"], v["sample"]) == "grey"


def test_reviewer_hold_rate_counts_ticket_chat_and_photo_reviews_and_ignores_other_periods():
    """Verdicts from the auto-reply audit rows, the live chat detail and the photo assessments are pooled; rows outside the span are not counted."""
    chat = json.dumps({"reviewer": {"verdict": "hold", "reason": "r", "prompts": "reviewer_system:v2,reviewer_user:v1"}})
    photo = json.dumps({"verdict": "send", "reason": "ok", "prompts": "reviewer_photo_system:v1,reviewer_photo_user:v1"})
    d = data(audit=[audit("reviewer_approved", json.dumps({"prompts": "reviewer_system:v2"}), "Reviewer agent: approved – fine"),
                    audit("reviewer_held", json.dumps({"prompts": "reviewer_system:v2"}), "Reviewer agent: held – the reply states hours that are not in the document. Sent to Sara with the draft."),
                    audit("live_chat_handoff", chat), audit("reviewer_held", at=A - timedelta(hours=1))],
             photos=[{"at": NOON, "status": "ai", "reviewer": photo, "prompts": "", "reply_kind": "assessment", "likely_cause": "wear", "ticket_id": None}])
    m = h.compute(d, A, B, 1)["reviewer_hold_rate"]
    assert (m["num"], m["sample"], m["value"]) == (2, 4, 50.0)
    assert [r["reason"] for r in h.reviews(d, A, B) if r["verdict"] == "hold"][0] == "the reply states hours that are not in the document"
    assert {(r["kind"], r["version"]) for r in h.reviews(d, A, B)} == {("ticket", "v2"), ("chat", "v2"), ("photo", "v1")}


def test_edit_rate_splits_unchanged_edited_and_rejected_and_skips_unmeasured_rows():
    """Unchanged = text equals the AI original; edited counts with a similarity; rejected counts; a NULL original, a fixed reply and an auto-sent AI reply are not measured."""
    d = data(replies=[reply(1), reply(2, draft="Hello, dear customer, thanks"), reply(3, status="rejected", draft="x"), reply(4, orig=None), reply(5, fixed=True),
                      reply(6, source="ai"), reply(7, source="ai_edited", draft="Different text entirely")])
    m = h.compute(d, A, B, 1)["edit_rate"]
    assert (m["unchanged"], m["edited"], m["rejected"], m["sample"]) == (1, 2, 1, 4)
    assert m["value"] == 75.0 and m["changed_pct"] > 0
    assert [e["outcome"] for e in h.edits(d, A, B)] == ["unchanged", "edited", "rejected", "edited"]


def test_edit_rate_with_only_old_rows_is_not_measured():
    """Every draft predates the migration (NULL original): sample 0, value None, so the page says it is still measuring."""
    m = h.compute(data(replies=[reply(i, orig=None) for i in range(1, 6)]), A, B, 1)["edit_rate"]
    assert m["sample"] == 0 and m["value"] is None and m["changed_pct"] is None


def test_reopen_rate_counts_replies_followed_by_a_reopen():
    """Of the AI replies sent in the span, those whose ticket was reopened afterwards (not before) count; a human-only reply is not in the base."""
    d = data(replies=[reply(1, ticket=1), reply(2, ticket=2), reply(3, ticket=3, orig=None, source=None)],
             audit=[audit("ticket_reopened", ticket=1, at=NOON + timedelta(hours=1)), audit("ticket_reopened", ticket=2, at=NOON - timedelta(hours=1))])
    m = h.compute(d, A, B, 1)["reopen_rate"]
    assert (m["num"], m["sample"], m["value"]) == (1, 2, 50.0)


def test_resolved_without_a_person_counts_tickets_and_chats_once_each():
    """A ticket with a sent automatic reply and a chat the AI answered (no ticket made) count as AI-handled; a chat that became a ticket is counted only as the ticket."""
    d = data(tickets=[{"at": NOON, "id": 1, "auto_reply_state": "sent", "injection_suspected": 0}, {"at": NOON, "id": 2, "auto_reply_state": "blocked", "injection_suspected": 0}],
             chat=[{"at": NOON, "id": 1, "session_id": 7, "role": "ai", "outcome": "answered", "ticket_id": None}, {"at": NOON, "id": 2, "session_id": 8, "role": "system", "outcome": "handoff: x", "ticket_id": 2}])
    m = h.compute(d, A, B, 1)["ai_resolved_rate"]
    assert (m["num"], m["sample"], m["value"]) == (2, 3, 66.7)


def test_handoffs_are_counted_with_their_reasons_across_chat_tickets_and_ask_docs():
    """Chat hand-offs and gates, blocked tickets and Ask Docs with no document are hand-offs; answered chats and sent tickets are attempts that did not hand off."""
    d = data(chat=[{"at": NOON, "id": 1, "session_id": 1, "role": "system", "outcome": "handoff: AI auto-reply is switched off", "ticket_id": None},
                   {"at": NOON, "id": 2, "session_id": 1, "role": "system", "outcome": "photo: handoff: photo not usable (poor)", "ticket_id": None},
                   {"at": NOON, "id": 3, "session_id": 1, "role": "ai", "outcome": "answered: confidence 0.9", "ticket_id": None}],
             blocked=[{"at": NOON, "id": 1, "auto_reply_reason": "Not sent automatically: confidence is low", "auto_reply_state": "blocked"},
                      {"at": NOON, "id": 2, "auto_reply_reason": None, "auto_reply_state": "sent"}],
             audit=[audit("ask_docs", outcome="The documents did not hold the answer."), audit("ask_docs", outcome="2 of 3 documents cited.")])
    m = h.compute(d, A, B, 1)["handoff_rate"]
    assert (m["num"], m["sample"]) == (4, 7)
    assert {g["reason"] for g in h.top_reasons([x["reason"] for x in h.handoffs(d, A, B)[0]], cfg.HANDOFF_GROUPS)} == {
        "AI auto-reply switched off", "Photo not usable", "Low confidence or not eligible", "No matching document"}


def test_photo_override_rate_counts_only_decided_assessments():
    """Confirmed versus overridden among assessments a person decided on; undecided ones are ignored; no decisions means None."""
    ph = lambda st: {"at": NOON, "status": st, "reviewer": None, "prompts": "photo_check_system:v2", "reply_kind": "assessment", "likely_cause": "wear", "ticket_id": 1}  # noqa: E731
    m = h.compute(data(photos=[ph("confirmed"), ph("confirmed"), ph("overridden"), ph("ai")]), A, B, 1)["photo_override_rate"]
    assert (m["num"], m["sample"], m["confirmed"], m["value"]) == (1, 3, 2, 33.3)
    assert h.compute(data(photos=[ph("ai")]), A, B, 1)["photo_override_rate"]["value"] is None


def test_speed_ignores_batch_rows_and_errors_and_reports_median_and_p95_per_feature():
    """Latency 0 (batch results) and failed calls are not response times; the p95 is the nearest rank; each feature gets its own row."""
    rows = [usage("draft", ms=ms * 1000) for ms in range(1, 21)] + [usage("draft", ms=0), usage("draft", ms=99000, status="error"), usage("reviewer", ms=1000)]
    d = data(usage=rows)
    assert h.compute(d, A, B, 1)["latency_p95"]["value"] == 19.0
    by = {r["feature"]: r for r in h.feature_speed(d, A, B)}
    assert by["draft"] == {"feature": "draft", "calls": 22, "errors": 1, "median_s": 10.5, "p95_s": 19.0} and by["reviewer"]["median_s"] == 1.0


def test_cost_per_ticket_joins_chat_cost_to_its_ticket_and_ignores_unattributed_calls():
    """Calls for a ticket and for the chat that became it are one unit; a chat with no ticket is its own unit; Ask Docs style calls (no id) are left out."""
    d = data(usage=[usage(cost=0.02, ticket=1), usage(cost=0.03, chat=9), usage(cost=0.05, chat=10), usage(cost=0.9)],
             sessions=[{"id": 9, "ticket_id": 1}, {"id": 10, "ticket_id": None}],
             tickets=[{"at": NOON, "id": 1, "auto_reply_state": "sent", "injection_suspected": 0}])
    m = h.compute(d, A, B, 1)
    assert m["cost_per_ticket"]["sample"] == 2 and m["cost_per_ticket"]["value"] == 0.05 and m["cost_per_ticket"]["total"] == 0.1
    assert m["cost_per_ai_resolved"] == {"value": 0.05, "sample": 1}


def test_spend_is_measured_against_the_cap_for_the_days_in_the_period(monkeypatch):
    """Only the automatic features count, as the cost cap does; the cap scales with the number of days; no calls means no value."""
    monkeypatch.setattr(h.config, "DAILY_AUTO_COST_CAP_USD", 2.0)
    d = data(usage=[usage("auto_reply", cost=0.5), usage("draft", cost=9)])
    m = h.compute(d, A, B, 1)["spend_vs_cap"]
    assert m["value"] == 25.0 and m["spent"] == 0.5 and m["cap"] == 2.0
    assert h.compute(d, A, B, 7)["spend_vs_cap"]["value"] == 3.6 and h.compute(data(), A, B, 1)["spend_vs_cap"]["value"] is None


def test_error_retry_and_cache_rates():
    """Errors over all calls; retries over triage analyses; cache hits over all input tokens including cached ones, on successful calls only."""
    d = data(usage=[usage(inp=200, read=800), usage(inp=1000), usage(status="error")],
             audit=[audit("triage", json.dumps({"prompt_version": "v9"}), ticket=1), audit("triage", ticket=2), audit("triage_retry", ticket=2)])
    m = h.compute(d, A, B, 1)
    assert (m["error_rate"]["num"], m["error_rate"]["sample"], m["error_rate"]["value"]) == (1, 3, 33.3)
    assert (m["retry_rate"]["num"], m["retry_rate"]["sample"], m["retry_rate"]["value"]) == (1, 2, 50.0)
    assert (m["cache_hit_rate"]["num"], m["cache_hit_rate"]["tokens"], m["cache_hit_rate"]["value"]) == (800, 2000, 40.0)
    assert h.compute(data(usage=[usage(inp=0)]), A, B, 1)["cache_hit_rate"]["value"] is None   # no input tokens: nothing to divide by


def test_guardrail_triggers_are_counted_by_kind():
    """Injection flags, blocked wording, vendor-name blocks and reviewer holds are separate counts that add up."""
    d = data(tickets=[{"at": NOON, "id": 1, "auto_reply_state": None, "injection_suspected": 1}, {"at": NOON, "id": 2, "auto_reply_state": None, "injection_suspected": 0}],
             audit=[audit("photo_check", outcome="handoff: the reply contains 'refund'"), audit("photo_check", outcome="handoff: the reply contains 'claude'"), audit("photo_check", outcome="assessment: wear"),
                    audit("reviewer_held", json.dumps({"prompts": "reviewer_system:v2"}), "Reviewer agent: held – x")],
             chat=[{"at": NOON, "id": 1, "session_id": 1, "role": "system", "outcome": "handoff: the reply names the AI vendor", "ticket_id": None}])
    g = h.guardrails(d, A, B)
    assert g == {"injection": 1, "wording": 1, "vendor": 2, "holds": 1, "total": 5}


def test_by_prompt_version_splits_each_quality_number_by_the_version_that_produced_it():
    """Reviewer, draft, live chat, photo and triage rows are grouped per prompt version; unknown versions are their own row."""
    d = data(audit=[audit("reviewer_approved", json.dumps({"prompts": "reviewer_system:v2"}), "Reviewer agent: approved – ok"),
                    audit("reviewer_held", json.dumps({"prompts": "reviewer_system:v3"}), "Reviewer agent: held – no"),
                    audit("live_chat_answer", json.dumps({"prompts": "chat_classify:v2"})), audit("live_chat_handoff", json.dumps({"prompts": "chat_classify:v2"})), audit("live_chat_handoff"),
                    audit("triage", json.dumps({"prompt_version": "v9"}), ticket=1), audit("triage", json.dumps({"prompt_version": "v9"}), ticket=2), audit("triage_retry", ticket=2)],
             drafts=[{"at": NOON, "detail": "ticket=5 reply=1 prompts=draft_system:v5,draft_user:v5"}, {"at": NOON, "detail": "ticket=5 reply=2 prompts=draft_system:v4,draft_user:v4"}],
             replies=[reply(1), reply(2, draft="changed a lot of this text"), reply(3, draft="changed")])
    rows = {(r["area"], r["version"]): r for r in h.by_version(d, A, B)}
    assert rows[("Reviewer", "v2")]["value"] == 0.0 and rows[("Reviewer", "v3")]["value"] == 100.0
    assert rows[("AI drafts", "v5")]["value"] == 0.0 and rows[("AI drafts", "v4")]["value"] == 100.0 and rows[("AI drafts", "unknown")]["cases"] == 1
    assert rows[("Live chat", "v2")]["value"] == 50.0 and rows[("Live chat", "unknown")]["value"] == 100.0
    assert rows[("Ticket analysis", "v9")]["cases"] == 2 and rows[("Ticket analysis", "v9")]["value"] == 50.0


def test_change_is_none_when_either_side_has_no_value():
    """The change against the previous period needs both numbers."""
    assert h.change(10, 4) == 6 and h.change(None, 4) is None and h.change(4, None) is None and h.change(0, 0) == 0
