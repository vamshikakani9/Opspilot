"""Static checks on what the agent is allowed to do."""
from app import agent


def test_agent_has_no_send_or_approve_tool():
    names = [t["name"] for t in agent.AGENT_TOOLS]
    assert names == ["search_docs", "draft_reply"]
    assert not any(w in n for n in names for w in ("send", "approve", "publish"))


def test_triage_enums_are_closed_sets():
    props = agent.TRIAGE_TOOL["input_schema"]["properties"]
    assert set(props["priority"]["enum"]) == {"low", "medium", "high", "urgent"}
    assert set(props["sentiment"]["enum"]) == {"positive", "neutral", "negative"}
    assert "billing" in props["category"]["enum"]
