---
description: Read-only audit of OpsPilot's safety invariants (human approval, usage tracking, read-only SQL, immutable prompts, secrets)
---

Audit the repo against these invariants. Make no edits. For each, report PASS or FAIL with `file:line` evidence:

1. **Human approval:** no agent tool sends or approves. Check the tool definitions in `backend/app/agent.py` and `backend/app/analytics.py`; `block_send_tools` is registered in `backend/hooks/__init__.py`; only the approve endpoint in `backend/app/main.py` calls `outbox.deliver()` and sets `status='sent'`.
2. **Usage tracking:** no direct `client.messages.create` / `.messages.stream` outside `backend/usage_tracking/`.
3. **Read-only analytics:** `mcp_server/server.py` still has the single-SELECT check, `FORBIDDEN` keywords, `EXECUTE AS USER`, `REVERT` in a `finally`, the query timeout and the row cap; migration `004_readonly_user.sql` grants `SELECT` only on `tickets`, `replies`, `documents`.
4. **Immutable prompts:** `git diff` of `backend/prompts/*/v*.md` against the last commit shows no modified existing version (new files are fine).
5. **No forced tool_choice** anywhere in `backend/app/`.
6. **Secrets:** `.env` is ignored by git and not tracked (`git ls-files .env` is empty); no API-key-looking string (`sk-ant-` followed by real characters) in tracked files.
7. **Migrations:** no applied migration was modified (`python db\migrate.py --status` shows no checksum error).

End with a one-line verdict. If anything FAILs, explain the risk and the smallest fix, but do not make it unless I ask.
