"""The hook chain mechanics, independent of the real hooks."""
import pytest

import hooks
from app import db
from hooks import HookBlocked, run_tool
from hooks.post_tool import audit_tool_call


@pytest.fixture
def clean_registry(monkeypatch):
    monkeypatch.setattr(hooks, "PRE_HOOKS", {})
    monkeypatch.setattr(hooks, "POST_HOOKS", {})
    return hooks


def test_hooks_run_wildcard_first_then_tool_specific_in_order(clean_registry):
    order = []
    clean_registry.PRE_HOOKS.update({
        "*": [lambda t, i: order.append("star") or i],
        "x": [lambda t, i: order.append("x1") or i, lambda t, i: order.append("x2") or i],
    })
    run_tool("x", {}, lambda i: "ok")
    assert order == ["star", "x1", "x2"]


def test_pre_hooks_only_run_for_their_tool(clean_registry):
    ran = []
    clean_registry.PRE_HOOKS["other"] = [lambda t, i: ran.append(1) or i]
    run_tool("x", {}, lambda i: "ok")
    assert ran == []


def test_pre_hook_can_rewrite_input_and_fn_sees_the_rewrite(clean_registry):
    clean_registry.PRE_HOOKS["x"] = [lambda t, i: {**i, "n": i["n"] + 1}]
    assert run_tool("x", {"n": 1}, lambda i: i["n"]) == (2, False)


def test_blocked_call_never_runs_the_tool_or_post_hooks(clean_registry):
    def deny(t, i):
        raise HookBlocked("nope")
    ran = []
    clean_registry.PRE_HOOKS["x"] = [deny]
    clean_registry.POST_HOOKS["*"] = [lambda t, i, r: ran.append("post") or r]
    result, is_error = run_tool("x", {}, lambda i: ran.append("tool"))
    assert is_error and result == "Blocked by hook: nope" and ran == []


def test_post_hooks_chain_on_the_result(clean_registry):
    clean_registry.POST_HOOKS["*"] = [lambda t, i, r: r + "1", lambda t, i, r: r + "2"]
    assert run_tool("x", {}, lambda i: "r") == ("r12", False)


def test_a_failing_tool_propagates_its_error(clean_registry):
    def tool(i):
        raise ValueError("tool broke")
    with pytest.raises(ValueError):
        run_tool("x", {}, tool)


def test_real_registry_blocks_send_for_every_tool_name():
    assert [h.__module__ for h in hooks.PRE_HOOKS["*"]] == ["hooks.pre_tool.block_send_tools"]


def test_audit_hook_never_breaks_the_agent_when_the_database_fails(monkeypatch):
    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db, "audit", down)
    assert audit_tool_call.hook("search_docs", {"query": "x"}, "result") == "result"


def test_audit_hook_truncates_huge_inputs(monkeypatch):
    got = []
    monkeypatch.setattr(db, "audit", lambda actor, action, detail="", **k: got.append((actor, action, detail)))
    audit_tool_call.hook("search_docs", {"query": "x" * 5000}, "r")
    assert got[0][:2] == ("agent", "tool:search_docs") and len(got[0][2]) <= 1000
