"""Which product feature each test belongs to.

Every test belongs to exactly one feature. Most test files map to one feature (FILE_FEATURE); a few files cover
several, so RULES picks the feature from the test's name (first matching pattern wins, otherwise the file's default).
conftest.py applies the result as a pytest marker (`pytest -m documents`) and FAILS the run for any test it cannot
place, so a new test file must be added here before it can run.
"""
import re

FEATURES = {
    "auth": "Sign-in, sessions, lockout, roles and the origin guard",
    "ai_health": "AI Health page: reviewer, edit, reopen, hand-off, cost, speed, cache and safety numbers per period with traffic lights, prompt-version split, drill-down; cost attribution and the saved AI original draft",
    "photo_check": "Photo damage check: a customer photo in the live chat or a new ticket, the AI assessment, the warranty status, the reply built in code, staff confirm or override, the Photo checks tile",
    "live_chat": "Live chat on the Lumo website: chat tables (migration 025), the switch, answers, hand-over to a person",
    "portal": "Customer portal: own-ticket shapes, ownership, hidden fields, rate limit, ops customer dropdown, migration 011",
    "actions": "Lumo action tools (BR-27): mock orders, plan and invoices, ownership-checked lookups, customer-click actions",
    "assignment": "Ops profiles, assignment rules, scoring, the validator and the atomic assign",
    "tickets": "Create, list, filter and view tickets; request validation",
    "triage": "AI triage: category, priority and sentiment as validated structured output",
    "drafting": "AI draft agent: searches documents, saves a pending reply, defers to a human",
    "approval": "Human approval: approve/reject as the signed-in user, delivery, failure handling",
    "documents": "Knowledge-base documents: add, delete, upload (text, PDF and Word files)",
    "search": "Document search and ranking",
    "ask_docs": "Ask Docs: streamed answers from the documents with citations, and the not-found answer",
    "analytics": "Manager analytics chat and the MCP server tools",
    "safety": "Guardrails: no send tool for the agent, tool hooks, read-only SQL, SQL validation",
    "claude_errors": "Claude failure handling (rate limit, timeout, refusal, truncation) and API-key config",
    "llm_layer": "Central Claude client: per-task settings, usage tracking and stop-reason checks on every call",
    "usage": "Token counting, cost calculation, usage logging and the usage dashboard",
    "security": "Untrusted text handled as data: wrapping, injection hints for the reviewer, card and secret redaction",
    "auto_reply": "AI auto-reply (BR-24): the safety checks, the grounded reply and its post-checks, the decision record",
    "prompts": "Versioned prompts",
    "database": "Database migrations and seed data",
    "audit_outbox": "Audit log and outbox",
    "end_to_end": "Whole ticket lifecycle across the system",
    "ai_quality": "AI quality evaluation: dataset checks and live evals (live ones need a key)",
    "test_tooling": "The test report and feature map themselves",
}

FILE_FEATURE = {
    # unit
    "test_agent_definition.py": "safety",
    "test_ai_errors.py": "claude_errors",
    "test_config_key.py": "claude_errors",
    "test_cost_calculator.py": "usage",
    "test_extract.py": "documents",
    "test_hook_registry.py": "safety",
    "test_hooks.py": "safety",
    "test_llm_client.py": "llm_layer",
    "test_llm_models.py": "llm_layer",
    "test_mcp_sql_validation.py": "safety",
    "test_migrate_tool.py": "database",
    "test_models_and_validation.py": "tickets",
    "test_outbox_delivery.py": "approval",
    "test_prompts.py": "prompts",
    "test_plugin_sync.py": "test_tooling",
    "test_claude_code_hook.py": "test_tooling",
    "test_reporting.py": "test_tooling",
    "test_redaction.py": "security",
    "test_search_ranking.py": "search",
    "test_search_terms.py": "search",
    "test_token_counter.py": "usage",
    "test_untrusted.py": "security",
    "test_usage_guard.py": "usage",
    # integration
    "test_agent_flow.py": "drafting",
    "test_ai_failures.py": "claude_errors",
    "test_analytics_loop.py": "analytics",
    "test_api.py": "tickets",
    "test_auth.py": "auth",
    "test_assignment_scoring.py": "assignment",
    "test_assignment_db.py": "assignment",
    "test_auto_assign.py": "assignment",
    "test_intent.py": "triage",
    "test_auto_reply.py": "auto_reply",
    "test_auto_send.py": "auto_reply",
    "test_auto_draft.py": "auto_reply",
    "test_auto_reply_logic.py": "auto_reply",
    "test_intent_logic.py": "triage",
    "test_portal.py": "portal",
    "test_signup.py": "portal",
    "test_lifecycle.py": "portal",
    "test_reopen_flow.py": "portal",
    "test_demo_ready.py": "portal",
    "test_reviewer_agent.py": "auto_reply",
    "test_reviewer_sources.py": "auto_reply",
    "test_billing_info.py": "auto_reply",
    "test_auto_reply_evaluate.py": "auto_reply",
    "test_ai_health_metrics.py": "ai_health",
    "test_ai_health.py": "ai_health",
    "test_photo_store.py": "photo_check",
    "test_photo_reply.py": "photo_check",
    "test_photo_check.py": "photo_check",
    "test_live_chat_migration.py": "live_chat",
    "test_live_chat.py": "live_chat",
    "test_live_chat_pipeline.py": "live_chat",
    "test_live_chat_handoff.py": "live_chat",
    "test_lumo_data.py": "actions",
    "test_order_reply.py": "actions",
    "test_warranty_reply.py": "actions",
    "test_password_reset.py": "actions",
    "test_password_reply.py": "actions",
    "test_plan_actions.py": "actions",
    "test_address_actions.py": "actions",
    "test_invoice_actions.py": "actions",
    "test_action_daily_limit.py": "actions",
    "test_plan_reply.py": "actions",
    "test_action_eval.py": "actions",
    "test_live_actions.py": "ai_quality",
    "test_help_articles.py": "documents",
    "test_team.py": "assignment",
    "test_mcp_tools.py": "analytics",
    "test_result_table.py": "analytics",
    "test_analytics_table.py": "analytics",
    "test_analytics_overview.py": "analytics",
    "test_migrations.py": "database",
    "test_readonly_enforcement.py": "safety",
    "test_search.py": "search",
    "test_security_flow.py": "security",
    "test_quick_wins.py": "drafting",
    "test_auto_triage.py": "triage",
    "test_batch_triage.py": "triage",
    "test_regenerate.py": "approval",
    "test_edit_ticket.py": "tickets",
    "test_triage_retry.py": "triage",
    "test_ask_docs.py": "ask_docs",
    "test_ask_docs_logic.py": "ask_docs",
    "test_reply_from_docs.py": "ask_docs",
    "test_customer_history.py": "drafting",
    "test_attachments.py": "drafting",
    "test_attachment_eval_plumbing.py": "drafting",
    "test_attachments_logic.py": "drafting",
    "test_customer_history_logic.py": "drafting",
    "test_streaming_usage.py": "usage",
    "test_ticket_lifecycle.py": "end_to_end",
    "test_usage_dashboard.py": "usage",
    "test_eval_results_logic.py": "usage",
    "test_eval_runs.py": "usage",
    # evaluation
    "test_dataset.py": "ai_quality",
    "test_live_quality.py": "ai_quality",
    "test_live_assignment.py": "assignment",
    "test_live_intent.py": "ai_quality",
}

RULES = {
    "test_api.py": [
        (r"^test_(approve|reviewer_name|reply_cannot|reject|failed_delivery|unknown_transport|approval_is|unknown_reply|deciding_a_reply)", "approval"),
        (r"^test_document", "documents"),
        (r"^test_(audit|outbox)", "audit_outbox"),
        (r"^test_usage", "usage"),
    ],
    "test_agent_flow.py": [
        (r"^test_triage", "triage"),
        (r"^test_agent_can_never_send", "safety"),
        (r"^test_(every_claude_call|failed_claude_call)", "usage"),
        (r"^test_tool_calls_are_audited", "audit_outbox"),
    ],
    "test_quick_wins.py": [
        (r"^test_triage", "triage"),
        (r"^test_analytics", "analytics"),
        (r"^test_docx|^test_word", "documents"),
        (r"^test_pii", "security"),
    ],
    "test_agent_definition.py": [(r"^test_triage", "triage")],
    "test_hooks.py": [(r"^test_(empty_draft|oversized_draft|draft_is_trimmed)", "drafting")],
    "test_models_and_validation.py": [
        (r"^test_(token_usage|usage_record|zero_usage|cost_breakdown)", "usage"),
        (r"^test_document_and_decision", "documents"),
    ],
}

assert set(FILE_FEATURE.values()) <= set(FEATURES), "FILE_FEATURE uses an unknown feature"
assert all(f in FEATURES for rules in RULES.values() for _, f in rules), "RULES uses an unknown feature"


def feature_for(filename: str, test_name: str) -> str | None:
    """The feature for a test, or None if its file is not in FILE_FEATURE (an unmapped file)."""
    default = FILE_FEATURE.get(filename)
    if default is None:
        return None
    base = test_name.split("[", 1)[0]
    for pattern, feature in RULES.get(filename, []):
        if re.search(pattern, base):
            return feature
    return default
