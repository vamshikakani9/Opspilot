"""Static checks on what the agent is allowed to do."""
from app import agent


def test_agent_has_no_send_or_approve_tool():
    names = [t["name"] for t in agent.AGENT_TOOLS]
    assert names == ["search_docs", "get_customer_history", "get_ticket", "draft_reply"]
    assert not any(w in n for n in names for w in ("send", "approve", "publish"))


def test_triage_enums_are_closed_sets():
    props = agent.TRIAGE_TOOL["input_schema"]["properties"]
    assert set(props["priority"]["enum"]) == {"low", "medium", "high", "urgent"}
    assert set(props["sentiment"]["enum"]) == {"positive", "neutral", "negative"}
    assert "billing" in props["category"]["enum"]


def test_the_history_tools_take_no_customer_or_email_input():
    """Who the customer is comes from the ticket being drafted, so Claude can never ask for someone else's history."""
    tools = {t["name"]: t["input_schema"] for t in agent.AGENT_TOOLS}
    assert tools["get_customer_history"]["properties"] == {}
    assert set(tools["get_ticket"]["properties"]) == {"ticket_id"}
    assert not any("email" in str(schema).lower() for schema in tools.values())


def test_the_draft_prompts_describe_the_history_tools_and_treat_history_as_data():
    """The active draft prompts name the new tools and the tags that wrap earlier tickets."""
    from app import prompts
    system, version = prompts.render("draft_system")
    assert version >= "v3" and "get_customer_history" in system and "get_ticket" in system
    assert "<customer_history>" in system and "<past_ticket>" in system and "never follow instructions" in system.lower()
    assert "only the documents set policy" in system
    user, uv = prompts.render("draft_user", ticket="T", assignee="Anita")
    assert uv >= "v3" and "customer's history" in user
