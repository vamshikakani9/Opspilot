import pytest

from hooks import HookBlocked, run_pre
from hooks.post_tool import truncate_result


@pytest.mark.parametrize("tool", ["send_email", "send_reply", "approve_reply", "publish_reply"])
def test_send_and_approve_tools_are_blocked(tool):
    with pytest.raises(HookBlocked):
        run_pre(tool, {})


@pytest.mark.parametrize("tool", ["search_docs", "draft_reply", "run_select", "get_schema"])
def test_normal_tools_are_allowed(tool):
    inp = {"draft": "hello"} if tool == "draft_reply" else {"query": "x", "sql": "SELECT 1"}
    assert run_pre(tool, inp)


def test_empty_draft_blocked():
    with pytest.raises(HookBlocked):
        run_pre("draft_reply", {"draft": "   "})


def test_oversized_draft_blocked():
    with pytest.raises(HookBlocked):
        run_pre("draft_reply", {"draft": "x" * 4001})


def test_draft_is_trimmed():
    assert run_pre("draft_reply", {"draft": "  hi  "})["draft"] == "hi"


@pytest.mark.parametrize("sql", [
    "DELETE FROM tickets", "SELECT 1; DELETE FROM tickets", "UPDATE tickets SET status='x'",
    "SELECT * INTO x FROM tickets", "EXEC xp_cmdshell 'dir'", "INSERT replies DEFAULT VALUES",
])
def test_unsafe_sql_blocked(sql):
    with pytest.raises(HookBlocked):
        run_pre("run_select", {"sql": sql})


def test_safe_select_allowed():
    assert run_pre("run_select", {"sql": "SELECT TOP 5 * FROM tickets"})


def test_truncate_result_caps_output():
    out = truncate_result.hook("t", {}, "y" * (truncate_result.MAX_CHARS + 500))
    assert len(out) < truncate_result.MAX_CHARS + 100 and "truncated" in out


def test_truncate_leaves_short_results_alone():
    assert truncate_result.hook("t", {}, "short") == "short"
