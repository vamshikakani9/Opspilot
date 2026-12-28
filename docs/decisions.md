# Decisions

A short record of decisions that change how OpsPilot behaves. Newest first. Each entry says what was decided, why, and what it affects.

## 2026-12-21: Assignment engine details chosen in Step 2

**Decisions.**
- `ops_profiles.active` means on leave; `users.is_active` stays the account switch. Both must be on to be assigned.
- A similar earlier ticket gives the continuity +2 only if it is resolved, has an assignee and belongs to the same customer. Claude's hint about any other ticket is ignored.
- A full tie is decided by username after fewer open tickets, so the result never changes between runs.
- Past demo tickets use `assignment_source = 'manual'`, so they do not pretend Claude assigned them.
- The five held-out cases are stored as data (`evaluations/tests/evaluation/assignment_cases.json`) and checked offline against the rule-based scorer. The live eval that asks Claude is added in Step 3, when the analysis call exists.
- The 12 first demo tickets are removed from databases that still have them, unless someone has worked on them (a reply or outbox row), and replaced by 10 per-customer past tickets.

**Affects.** `backend/app/assignment.py`, migration 010, `db/seed_demo_team.py`, `db/seed.sql`, `docs/assignment-scoring.md`.

## 2026-12-21: Tests now run on their own database, after one touched the dev database

**What happened.** While adding the Step 1 sign-in tests, the route-by-route role check (`test_every_route_checks_the_role`) called every route in the API with real ids as a signed-in lead. It ran against the dev database `opspilot`, because every integration test used it. Calls that passed the role check really ran, and one of them deleted a seeded document. The batch-triage route was also reachable; no job row from it was found. No Claude call was made (there is no API key), so nothing was spent and nothing was sent.

**What we know about the damage.** It is partly inferred, because the test cleanup removes the audit rows a test creates.
- The seeded document "Refund Policy" (id 1, created 2026-12-18 05:41 UTC) was deleted. The later `test_seed_is_idempotent` run re-created it as id 1870 at 2026-12-21 09:01:26 UTC. Its content is the seed's; its id and created time differ from before.
- Document, ticket and reply counts, and the users, matched the seed afterwards. Whether any ticket status or text was changed is unverified. The 13 tickets are the 12 seed ones plus ticket 432 (created 2026-12-18).
- The audit rows 2392, 2393 (`batch_triage_started/finished`, 2026-12-18 10:24 UTC) and 5433 (`ask_docs`, 2026-12-18 14:03 UTC) are **not** from this incident. They were first reported as stray, but they are three days older and come from earlier work. An earlier version of this record said otherwise; it was wrong.
- No audit row from the incident survived: the rows its calls wrote were deleted by later test cleanup. The audit rows 16945 to 16958 (2026-12-21 09:07 UTC) and the usage rows 13431 and 13432 (09:06 UTC) are from a by-hand check of the sign-in routes, not from the tests.
- No rows were deleted to tidy this up. The audit log is left as it is.

**The fix.**
- The tests use a separate database, `opspilot_test` (the dev name plus `_test`). `python db\migrate.py --test-db` builds it, and `conftest.py` also builds it on every run. It builds the schema from the same migrations, using the same seed data and demo users.
- `conftest.py` replaces `DB_CONN` with the `_test` one before the app loads, and stops the run (exit code 3) if the name does not end in `_test`, or if the live connection reports a name that does not. `TEST_DB_CONN` can choose another test server, but a name without `_test` just gets it added, so the tests can never be pointed at the dev database.
- `migrate.py` rewrites the database name in memory when it runs a script against another database. The migration files and their checksums are untouched.
- The analytics MCP server is a separate process, so `analytics.py` now passes it the app's `DB_CONN`. Without that, the tests (and any custom `DB_CONN`) would have read the dev database through the analytics tools.
- Checked: a full backend run left every dev table's row count and highest id unchanged.

**Affects.** `evaluations/conftest.py`, `db/migrate.py`, `db/testdb.py`, `backend/app/analytics.py`, `.claude/rules/tests.md`, `database.md`.

## 2026-12-21: Sign-in details chosen in Step 1

**Decisions.**
- People sign in with a username (not an email). Tries made while an account is locked are not counted, so the lock ends 5 minutes after the fifth failure and cannot be extended by guessing.
- "Keep me signed in" lasts 7 days from sign-in and does not slide; a normal session slides 8 hours from last use. The tick starts unticked.
- Over-long input (username over 64, password over 128 characters) is refused before any bcrypt work, with the same message as a wrong password.
- A data-changing request whose `Origin` header names another site is refused (on top of SameSite=Lax).
- Passkey, SSO, "Forgot password" and the remembered-user card in the login design are left out (not built).

**Reason.** These keep the Step 1 rules simple and safe for a local demo. Accepted risk: anyone can lock an account for 5 minutes by failing its password 5 times.

**Affects.** `backend/app/auth.py`, `Login.jsx`, `test_auth.py`, the security and frontend rule files.

## 2026-12-21: The lead’s urgent bonus applies only when no main-expertise specialist has capacity

**Decision.** In assignment scoring, the ops lead’s +2 bonus for urgent tickets applies only when no specialist with the ticket’s category as main expertise has capacity. Before, any urgent ticket gave the lead +2.

**Reason.** Case H3 showed the lead outscoring an available expert. With Rahul (technical, main expert) at 6/8 and Sara at 1/5, an urgent technical ticket scored Sara 4.0 against Rahul 3.5, so the lead would take work that a free specialist should get. The lead should step in when the experts are full, not whenever a ticket is urgent.

**Affects.**
- `docs/assignment-scoring.md`: points table, worked examples (the source of truth).
- The requirement brief: scoring table, decision 21, few-shot example 2 and held-out cases H1 to H5.
- `backend/prompts/assign_examples/v1.md`: the instruction and example 2.
- Step 2: the scoring function and its tests (urgent with an available expert, urgent with the expert full, a category with no specialist as main expert).
- Step 3: the assignment prompt, which repeats the rule for Claude.

## 2026-12-21: Automatic assignment (Step 3): static tool schema, cached system block, daily cap in UTC

**Decision.**
- `record_triage` is the same for every request (`assignee` string or null, `similar_ticket_id` integer or null). The static instructions and examples are a `system` block with a cache breakpoint; the roster, history and ticket are in the user message.
- Code validates the answer (roster membership, hard rules, same-customer similar ticket), falls back to the ranking, else Needs a lead. Re-analysis never moves a ticket that has an assignee. Batch results are applied through the same function, so capacity is checked at apply time.
- `DAILY_AUTO_COST_CAP_USD` (default 1.00) counts feature `auto_triage` only; the day is UTC (00:00 UTC = 05:30 IST). A batch is refused whole when over the cap. An unpriced model is costed at the highest known price; startup stops if a key is set, `AUTO_TRIAGE` is on and the model has no price.
- No API key: no call and no error row; the ticket goes to Needs a lead ("AI analysis not configured").
- Triage prompt v6 also changes "support agent" to "ops user" and keeps order and invoice numbers in the summary and the history.

**Reason.** A per-request enum in the tool schema changes the cached prefix (tools, then system, then messages) and the cache would never hit. Validation in code gives the same safety.

**Affects.** `agent.py`, `auto_assign.py`, `cost_cap.py`, `batch.py`, `main.py` (`_auto_triage`), `history.py`, `cost_calculator.py`, `llm/models.py`, prompts `triage` v6 and `triage_system` v1, rule files, and the live eval `test_live_assignment.py` (not yet run).

## 2026-12-21: Customer portal (Step 4): created_via, 404 for other customers' ids, files only at creation

- The 10-a-day limit counts only tickets the customer raised (`tickets.created_via = 'portal'`, UTC day), so tickets ops created for them do not use it up. The 429 answer carries `resets_at` and the portal shows it in the browser's local time.
- Another customer's ticket or file returns the same 404 as a missing id, so ids cannot be probed.
- Customers cannot add or delete files after creating a ticket, and there is no customer reply box (not in the requirements).
- Replies show "Support - <team>", never the approver's name; only `sent` replies are shown, and the status is derived from timestamps so a pending draft is not revealed.
- A typed email on the ops form that exactly matches a customer account is linked to it, otherwise that ticket would be invisible to its owner.

**Affects.** `portal.py`, `attachments.py` (`prepare`, `store`, `file_response`), `auth.py` (`require_customer`), migration 011, `main.py` (`create_ticket`), `Portal.jsx`, ops `NewTicket`.

## 2026-12-21: Portal fixes after the first browser check; known risk: global ticket numbers

- The My tickets strip now reads from ticket states (new replies, open, all resolved, none). The Raise a ticket form has a drop zone with a removable file list, and shows the daily-limit note only when 3 or fewer tickets remain (`GET /api/portal/limit`: limit, remaining, resets_at).
- Button states: the generic `button:hover:not(:disabled)` (specificity 0,2,1) beat `.portal-primary:hover` (0,2,0), turning the purple button near-white under white text. Primary, secondary and link hover rules now end in `:not(:disabled)`; disabled primary buttons use a tinted fill (not opacity); active is darker. All states meet WCAG AA (lowest 5.4:1). The updates strip has a button only for new replies.
- **Known risk, not built:** customers see ticket numbers that are global sequential ids, so a number shows roughly how many tickets exist overall. Consider a per-customer reference later. Listed for the as-built BRD known risks.

**Affects.** `portal.py` (`/limit`), `Portal.jsx`, `api.js`, `styles.css`.

## 2026-12-21: Ops screens and ownership (Step 5)

- Approve, reject and regenerate need the assignee or the ops lead; an unassigned ticket can only be decided by the lead. Specialists can still open, analyse, edit and draft on any ticket. Denied approve and reassign attempts are audited (`action_denied`).
- Only the lead or the current assignee can reassign; a specialist cannot take an unassigned ticket (only the lead assigns those). A reason of 3 to 300 characters is required. Reassigning leaves a pending draft pending and keeps `similar_ticket_id`.
- Needs a lead in the UI is every open ticket with no assignee, regardless of `assignment_source`, including tickets from before auto-assignment (for example #432), so nothing is invisible to every queue. The ticket page says why in words.
- My queue shows open tickets only. Batch analysis start became lead-only (decision 8 of the brief; it was open to every ops user).
- Only the Tickets list and ticket page were restyled from design 7. The other ops pages keep their look; a later small step can restyle them.

**Affects.** `team.py`, `assignment.py` (`Person.display_name`, `Result.code`), `main.py` (`_decide`, list and detail shapes, backlog start), `Tickets.jsx`, `App.jsx`, `api.js`, `styles.css`.

## Tickets list restyle (design 7)

- Visual change only: tabs, filters, permissions, Needs a lead and reassign are unchanged. No backend change; the AI summary column uses the `summary` triage already stores in the list response.
- Design tokens moved to `frontend/src/tokens.css` with the original palette values copied exactly (a test pins them), so other pages look the same. New list styles are scoped `tk-*`; generic table and chip rules were not touched.
- Page width is capped at 1440px for this page only. The table uses a fixed layout so it fits about 1000px of content (1280px screens) without a horizontal scroll; the created time sits in the ticket's sub-line and sentiment under the priority chip.
- Next step is a label derived from status and owner (`nextStep`); it opens the ticket and never calls the AI, because analysis is a paid call.
- The lead's fifth tile is "Needs a lead", matching the tab. Tiles are highlighted (purple border and label) only while their count is above 0 and needs action: Drafts awaiting approval, and Needs a lead for the lead.
- Status chips use their own soft colours (New grey, Analysed blue, Draft ready teal, Resolved green), never the purple kept for actions such as Draft a reply and Assign. The role line says "Ops lead · N tickets need a lead" for the lead and "N open tickets assigned to you" for specialists.
- Skipped, with the reason in `.claude/rules/frontend.md`: anything needing SLA or due times, bulk approve, Snooze, cost or insight data, a last-seen feed, global search or notifications.
- Known follow-ups: glass top bar, the API-key banner and sidebar text that say Claude (shell), and "Claude" wording in the New ticket form and ticket page.

## BR-24 step 1: intent classification (AI auto-reply for informational tickets)

- Analysis now also records `intent` (informational or needs_action), `intent_confidence`, `is_english` and `injection_suspected` (migration 012, all nullable). Nothing is sent or replied automatically yet; later steps use these fields.
- The AI does not see the documents at triage time, so "informational" means only "a general question that asks for nothing to be done". Whether a document answers it is decided later by retrieval and a grounded, cited reply.
- A missing or invalid intent never fails the analysis: it is stored as needs_action, confidence 0, not English, injection suspected, so batch results and old-style answers behave as before and can never auto-reply.
- The `record_triage` tool schema stays static (cache-safe) and gains the four fields. Triage prompt v7 and `triage_system` v2 replace v6 and v1; the older files are untouched. **Because the triage prompt changed, the earlier triage eval and the assignment evals H1 to H5 must be re-run in the live step.** `assign_examples` v2 adds the four fields to every few-shot answer (Example 5 is informational, the other four needs_action; v1 is untouched), and a test validates every active example against the record_triage schema. Unverified until run live.
- The blocked-topic list (`config.BLOCKED_TOPIC_PHRASES`) uses phrases, not broad single words. The intent eval (`intent_dataset.json`, 32 labelled tickets, 15 informational) reports how many informational tickets it wrongly blocks (today: I05, a refund-policy question; blocking is the safe direction).
- Decisions for the later steps (approved): auto-reply only for tickets created in the portal; billing and account categories never; non-English never; injection hints can only block, never allow; the footer says only "Still need help? Choose it on your ticket in the portal." because there is no email channel yet. **BR-25 (email channel) will change that footer.**
- Eval scoring puts precision on informational first (a wrong automatic send costs more than a missed one); the live test has a precision floor of 0.9 and asserts no needs_action ticket would pass every intent check and the topic list. Recall is reported, never gated.

**Affects.** `agent.py` (`TRIAGE_TOOL`, `intent_fields`, `apply_triage`), `config.py`, `topics.py`, migration 012, prompts `triage` v7 and `triage_system` v2, `intent_eval.py`, `intent_dataset.json`, `test_live_intent.py`, `estimate_live_cost.py`.

## BR-24 step 2: auto-reply checks and the grounded reply (decides and records only)

- `auto_reply.consider` runs after the automatic analysis of a new ticket (only from `main._auto_triage`; not the Analyse button, batch results or re-analysis). It decides once per ticket (atomic claim on `tickets.auto_reply_state`), records the outcome on the ticket and audits it. **Nothing is held, queued, delivered or sent in this step**, no `replies` or `outbox` row is written and the ticket status never changes. The sending path, hold and Cancel/Edit come in step 3, which is also where CLAUDE.md's approval rule is amended.
- Migration 013 (earlier than first planned, because the switch and the outcome need a home): `app_settings` (switch `auto_reply_enabled`, **off by default**) and `tickets.auto_reply_*` columns. Step 3's migration becomes 014.
- Cheap checks, all listed in words, first failure is the headline: portal ticket, intent informational at or above 0.85, English, priority not high or urgent, sentiment not negative, category not billing or account, no attachments, no injection signs (decline-only), no blocked topic phrase, under 3 automatic replies per customer per UTC day (eligible, held and sent count). Then the paid gate: daily cost cap (`auto_reply` spend now counts with `auto_triage`), then retrieval (no document = no AI call).
- With the switch off the ticket stores the state and reason only: no audit row, no other check, no AI call. Audit rows (`auto_reply_blocked`, `auto_reply_eligible`, actor `auto_reply`) exist only for decisions made with the switch on. A ticket decided while off is never reconsidered when the switch is turned on later.
- Reply checks are code, not a second AI call. Always blocked: "we will" / "we'll", guarantee, promise, "by tomorrow", calendar dates, any blocked topic phrase (even if a document mentions it), the customer's email, masked data, over 1200 characters, no citation, NOT_FOUND. A time frame such as "within 3-5 working days" passes only when the same phrase is in a document the reply cites. Citation markers are removed from the customer text and the footer ("Still need help? Choose it on your ticket in the portal.") is appended by code; BR-25 will change the footer.
- Masking note: `redact_pii` also masks phone numbers and emails, so a reply that quotes a phone number from a document is blocked (safe direction).
- A decision stuck in `checking` for over 10 minutes (server stopped mid-decision) is closed as blocked "the check was interrupted" at startup, with an audit row.
- Injection hints are now allowed for exactly one purpose: stopping an auto-reply. `security.md` and the `untrusted.py` docstring say so.
- Portal responses are named-column shapes; a test fills every new column with markers and proves none reaches the customer. Prompts `auto_reply_system` / `auto_reply_user` v1; task `auto_reply` in `llm/models.py`. Unverified until run live (step 5).

**Affects.** `auto_reply.py`, `main.py` (`_auto_triage`, lifespan), `cost_cap.py`, `config.py`, `llm/models.py`, migration 013, prompts `auto_reply_*` v1, `security.md`, `untrusted.py` (docstring only).

## BR-24 step 3: hold, send, cancel, edit, reopen and the lead's switch

- **The approval rule has one documented exception.** The AI still has no send tool and `auto_reply.py` (which calls the AI) never mentions the outbox. A fixed non-AI job, `auto_send.send_due()`, sends an eligible AI reply after the hold, only while the lead's switch is on, and the sender re-checks the switch before each send. A test pins that only `main.py` (approve) and `auto_send.py` call `outbox.deliver(`. CLAUDE.md and the agent, tickets and security rule files were amended to say so; everything else in the rule stands.
- Eligible becomes a `replies` row (`status='held'`, `source='ai'`, stored `send_after` on the database clock). The hold is `AUTO_REPLY_HOLD_MINUTES` (0 to 60, default 5; bad values fall back to 5; demos use 1). **0 means instant:** after every check has passed, `auto_send.hold` sends that one reply at once through the same atomic claim (no held step, no countdown; audit `auto_reply_sent_now`, "AI reply sent straight away (no hold set)"); every check still runs first. A background thread polls every 15 s; because the time is stored, a restart loses nothing. Each move out of `held` is one atomic UPDATE, so a reply is sent, cancelled or edited once; the outbox's unique reply id stops a double delivery; a reply left `sending` by a crash is completed from the outbox or failed, never delivered twice.
- A failed delivery is recorded (failed outbox row, ticket blocked in words, audited) and never retried; the ticket follows the normal flow.
- Cancel and Edit (`/api/auto-replies/{id}/cancel`, `/edit`): the assignee or the lead (refusals audited as `action_denied`). Edit turns the reply into an ordinary pending draft (`ai_edited`) that only the approve route can send. A held reply blocks a manual draft and a status change with 409.
- Lead-only switch (`/api/settings/auto-reply`, audited with old and new value); switching off cancels all held replies at once.
- Reopen ("Still need help?", `/api/portal/tickets/{id}/reopen`): owner only, only for a ticket the AI answered, once; back to the same assignee or Needs a lead; state `reopened` so it can never be auto-replied again; no capacity check, so the assignee can be over capacity (shown in step 4).
- The portal still shows only `status='sent'` replies; its shapes gain `by_ai` per reply and `can_reopen`, nothing else.
- **Analytics:** `tickets.auto_reply_state = 'sent'` marks a ticket the AI answered (human-resolved = resolved and not `sent`); the read-only analytics user can already read it and `replies.source` (a test pins this). Step 4 list: teach the analytics prompt these columns (new `analytics_system` version) and decide how to count AI-answered tickets that were later reopened.
- Migration 014 adds `replies.source`, `replies.send_after`, an index for due rows and a unique index allowing one AI reply in flight per ticket.

**Affects.** `auto_send.py`, `auto_reply.py` (unchanged module boundary), `main.py` (routes, lifespan, 409 guards, seconds-left field), `portal.py` (reopen, `by_ai`, `can_reopen`), `config.py`, migration 014, CLAUDE.md and rule files, `LIVE_RUN.md`.


## BR-26: the Lumo customer website and sign-up (demo)

- **Separate app, no branding link.** `website/` is its own React + Vite app (port 5174) for the fictional Lumo brand; it shows no OpsPilot branding and calls only the existing customer API (login, logout, me, create ticket, list, detail, reopen) through a Vite proxy so cookies stay first-party. Portal response shapes are unchanged. The optional order number and topic on the ticket form are written into the ticket text, so no API field was added.
- **Origin.** `WEBSITE_ORIGINS` (config, env-overridable; default `localhost:5174` and `127.0.0.1:5174`) joins the origin guard and CORS. Nothing else in auth changed.
- **Cookie sharing.** Both apps use the cookie `opspilot_session`, and cookies ignore ports, so on one host the second sign-in replaces the first. Demos open the website at `http://127.0.0.1:5174` and OpsPilot at `http://localhost:5173`. The website treats a signed-in team member as signed out.
- **Sign-up (`POST /api/portal/signup`).** Customer accounts only. **No email verification: this is a demo**, so anyone can create an account with any email address; a real launch needs verification before an account can raise tickets. Password minimum 8 (sign-up only; the login rule is unchanged, so seeded demo accounts still work). Rate limit 5 per address per 10 minutes, kept in `login_attempts` (no migration); behind the Vite proxy every visitor shares one address, which is fine for a demo and must be revisited behind a real proxy. One generic message for a taken username or email.
- **Help articles are the single source** for the website and for auto-reply, loaded as documents titled `Lumo Help: <title>` by an idempotent loader that uses the lead-only API (audited) and never touches other documents. An updated article is replaced (new document id).
- **Invented demo facts.** Supported languages (English, Spanish, Japanese, French, Hindi, the four on the home page plus English) and "within 3-5 working days" delivery are made up so the two demo questions get a full answer; every other gap stays a `[PLACEHOLDER]`. New auto-reply check: a reply containing a `[PLACEHOLDER]` is blocked, so a gap can never reach a customer. Replace the invented facts before any real use.
- Intentionally not done here: a shared password-strength list, email on sign-up, CAPTCHA.

**Affects.** `website/`, `db/load_help_articles.py`, `portal.py` (signup), `auth.py` (`APP_ORIGINS`), `config.py` (`WEBSITE_ORIGINS`), `main.py` (CORS), `auto_reply.py` (placeholder check), `test_signup.py`, `test_help_articles.py`, CI (website job).

## BR-24 step 4 (slim, for the demo): chip, filter, AI reply card, Settings page

- Ops UI only, no backend change: the "Answered by AI" chip (ticket resolved with auto-reply state `sent`; own soft pink token pair `--chip-ai-*`, contrast-tested), an "AI replied" filter, the AI reply card on the ticket page (reply, sources, checks in words, countdown, Cancel and Edit for the assignee or lead, "Not sent automatically: <reason>" when blocked) and a lead-only Settings page with the auto-reply switch.
- Still to do from step 4: the customer-site label wording review, "over" on the team load strip when a reopen pushes someone past capacity, a new `analytics_system` prompt version that explains `tickets.auto_reply_state` and `replies.source`, and a decision on counting AI-answered-then-reopened tickets.

## BR-24 part 2b: auto-draft for tickets that need a person

- After the automatic analysis (and the auto-reply decision), `auto_draft.consider` has the reply agent write an ordinary pending draft, so it is ready when the assignee opens the ticket. Only the background analysis triggers it; a click on Analyse ticket does not, and ticket creation is never delayed. The agent still has no send tool; only the assignee or the lead can approve, edit, regenerate or reject the draft, as before.
- Once per ticket: `tickets.auto_draft_state` (migration 015) is an atomic claim (`UPDATE ... WHERE auto_draft_state IS NULL`). States: drafting, drafted, skipped, failed.
- Skipped, with the reason shown on the ticket ("No automatic draft: ..."): ticket resolved, analysis not finished, an AI reply is held or sent, a draft already exists, switch off, text looks like instructions to the AI, daily AI cost limit reached. Tickets that Need a lead are still drafted (only the lead can approve until someone is assigned).
- Cost: feature name `auto_draft`, counted by the daily automatic cap with `auto_triage` and `auto_reply`. Estimated 0.02 to 0.05 USD per draft, not yet measured live.
- Audit (actor `system`): `auto_draft_created` (reply id, model, prompt versions), `auto_draft_skipped`, `auto_draft_failed`. A failure leaves the manual Draft reply button.
- Lead-only switch `GET/PUT /api/settings/auto-draft` (`app_settings.auto_draft_enabled`, default ON, changes audited as `settings_changed`), on the Settings page next to auto-reply.

## BR-32: ticket lifecycle (a reply is not a solution)

- Sending a reply (approve route or `auto_send`) now sets status `waiting_customer` and `waiting_since` (migration 016), not `resolved`. `auto_reply_state='sent'` still means "answered by AI".
- The customer ends it: `POST /api/portal/tickets/{id}/confirm` (owner only, only while waiting) resolves with `resolved_by='customer'`; reopen (owner only, while waiting or within `REOPEN_DAYS`, default 7, after resolved) takes an optional note of up to 500 characters, shown to ops as "Customer says: ...", masked before any AI sees it, audited by length only; a reopened ticket is never auto-replied again.
- Auto-close: the 15-second poller in `auto_send` also runs `lifecycle.close_due()`, which resolves tickets waiting longer than `AUTO_CLOSE_MINUTES` (1 to 20160, default 4320, bad value gives 4320, never 0) with `resolved_by='auto_close'`. Stored times and an atomic UPDATE, so restarts lose nothing and nothing closes twice.
- Waiting tickets do not count towards a specialist's open load, open counts or Needs a lead.
- Decision: a ticket with no customer account (typed by ops) cannot confirm, so approving its reply resolves it at once (`resolved_by='person'`).
- Prompts: `draft_system` and `draft_user` v5 (written as the assigned specialist, never asks for card digits or passwords, no refund promises unless a document says so), `auto_reply_system` v2 (no "documents/guides" wording). Customer text no longer says "portal".
- Customer site: statuses Received, With our team, Replied: waiting for you, Solved, Closed; "Did this solve your problem?" card with countdown.

## Reopen: re-analysis, one AI follow-up, then a person (`reopen_flow.py`)

- When a customer presses "No, I still need help", the ticket is re-analysed once by the existing triage (original message, the reply they received, their note), which updates category, priority, sentiment and summary. The assignee stays unless the category changed; then the normal ranking picks the best person and the reason is logged (audit `reopen_reanalysed`). Prompts are unchanged: the earlier reply and the note travel as data in the ticket text, so live behaviour is unverified until a real run.
- **The AI gets at most one follow-up per ticket; after that a person always takes over.** It is allowed only on the first reopen (counted from `ticket_reopened` audit rows), when the lead's switch "AI follow-up after a reopen" (`app_settings.reopen_followup_enabled`, default ON in development, OFF elsewhere unless set, audited) and the auto-reply switch are on, the note is not a repeat of the original question or a plain "it did not help", and every auto-reply check passes for the note (informational and confident, documents found, no blocked topic or injection hint, not negative, under the customer's daily limit and the cost cap). The reply is held and sent only by `auto_send` (audit `auto_reply_followup_sent`); no draft is made then.
- Everything else gets an ordinary pending auto-draft (same switch, cost cap and claim-once rule, never sent, a person approves) with the reason in words: second reopen, switched off, repeated question, or the failed check. Without an API key or with automatic AI off, nothing runs.

## "Other" tickets go to a specialist, not the lead

- Every specialist now covers "other". For "other" the lead is considered only when no specialist has a free slot (escalations still reach the lead through the urgent bonus and manual reassignment); the lowest-load specialist wins by the normal scoring. The lead can still see and approve every ticket. `assignment.eligible` and `validate` enforce it, and `assign` accepts a specialist for "other" without an `ops_expertise` row.
- The released prompt `assign_examples` v2 still shows the lead for its example 5; the code overrules that pick (an invalid pick falls back to the rules). A v3 example is recommended but needs approval and a live eval, so it was not changed.

## Demo readiness: notes, sign-off, graceful handling

- **Every reopen note is kept** (`ticket_notes`, migration 023, additive; `tickets.reopen_note` stays as the latest). Lumo and OpsPilot threads show each note in time order, and triage and the draft read all of them, oldest first.
- **Customers never see staff names.** `reply_checks.normalise` turns a trailing staff-name sign-off in an AI draft into "Lumo Support team" when the draft is saved, and `signed_by_staff` refuses (422 on approve, a failed send for an automatic reply) any reply whose closing lines still name a staff member. No prompt change: the draft prompt still says it is written as the assignee, the code corrects the sign-off.
- **Lumo labels:** every reply is "Lumo Support team". AI-written replies (not fixed replies, not person-approved ones) get the grey line "Answered instantly by our AI assistant", controlled by `SHOW_AI_REPLY_NOTE` (default on).
- **Category** is `tickets.category_hint`, set from the Lumo form (one of the five options, otherwise ignored), shown to triage as a "Topic:" hint only and never part of the message.
- **Sentiment** is no longer shown anywhere in OpsPilot; triage still records it and a negative reading blocks auto-reply and the AI follow-up, worded "customer sounds upset".
- **Graceful handling (`graceful.py`, code only, no AI call, runs after triage):** off-topic (the AI says "other" and no Lumo word is in the text), test or gibberish messages get one fixed polite reply through the same checks, hold and sender as an AI reply (`replies.fixed`); a rude message is blocked so a person takes over with a draft. It needs the auto-reply switch on and obeys the daily limit. Another language and "no matching article" are handled by the existing checks (a person, with a draft). Lumo shows "Thanks, our team will reply." while a person is going to answer. The off-topic rule is a keyword heuristic; if the live triage reads these questions unreliably, new triage examples are the next step (needs approval and a live eval).
- **Help articles** (price and box, warranty, water and sweat, iPhone and Android, Pro features, countries, payment methods, cleaning, updates, battery "about 8 hours") only use facts from `product.js` and the existing articles; where no fact exists (warranty length, water rating, country list, payment methods) the article says so and points to a ticket.
## BR-27 step A1: mock Lumo data and the read-only customer pages (branch br-27-actions)

- Migration 017 (additive): `orders` (LUMO-##### from a sequence starting at 20800), `subscriptions`, `invoices` (INV-##### sequence), `password_resets` and `pending_actions` (used by later steps). A customer is a `users` row; deleting the user cascades to their orders, plan, invoices and reset tokens. No table is granted to `opspilot_ro` (a test pins it).
- `lumo.get_order_status(customer_id, order_number, actor)` filters by customer in SQL; a malformed, unknown or someone else's number all return `{"found": False}` with no detail, and every lookup is audited (`order_lookup`, with the ticket when there is one). The address and price are never selected for the API or the AI. Order numbers in free text are found by code (`order_numbers_in`), never by the AI.
- `GET /api/portal/orders` and `GET /api/portal/account` (customers only). Lumo gets the Track order page (`/orders`) and a read-only Account page (`/account`); the menu "Track order" now opens the real page.
- Demo data: `db/seed_lumo_data.py` (development only, with `migrate.py --seed`) gives Priya a shipped order and AI Pro yearly, Tom a packed order, Lena a delayed order and AI Pro monthly, Arjun a delivered order and Maria an order out for delivery with AI Pro monthly. A new sign-up gets one packed order, one active AI Pro and two invoices only when `ENV=development`.

## BR-27 step A6: the AI side of order status (branch br-27-actions)

- Triage gains `action_intent` (order_status, password_reset, plan_change, address_change, invoice_resend, none) in the static `record_triage` schema; prompt `triage` v8 and `assign_examples` v3 add it, v7 and v2 are kept. A missing or invalid value is stored as `none` (migration 018, nullable column). Only `order_status` is acted on in this step; the other four fall through to the old rules (needs_action goes to a person).
- Order status is a read, so it extends the BR-24 auto-reply path. **Code, not the AI, finds the order number** (`LUMO-#####` in the text) and reads the order through `lumo.get_order_status`, which filters by the ticket's customer in SQL; the AI never passes an id to a tool, so there is no cross-customer path to leak through. One named order is used; none named uses the account's only order; several orders and none named, more than one named, no order, an unknown or someone else's number, or a ticket with no account all go to a person with the reason in words (never naming anyone else's order).
- Always a person (each a check with its own sentence, shown on the ops card): delayed, lost or returned order; refund or money wording (the blocked-topic list); negative sentiment; high or urgent priority; confidence below the threshold; not English; injection hints; attachments; the customer's daily limit; a reopened ticket (the state is final). The category rule (billing or account) is lifted for order status only.
- The reply is written by `auto_reply_order_system` v1 from source 1 = the order facts (number, items, status, carrier, tracking, dates in one form; never the address, price or email) plus up to four help articles. Post-checks on top of the existing ones: any date other than the order's own is blocked, "will/should/shall" is blocked, a different order number is blocked, and the cited source must exist. The hold, countdown, cancel, edit, send, "Yes, solved" and auto-close are unchanged; the stored sources list only real document ids.
- Every lookup is audited (`order_lookup`, actor `auto_reply`, with the ticket); the ops card shows "Order looked up: LUMO-20791 · shipped" as a check row.
- Eval: `action_dataset.json` (34 labelled tickets), `action_eval.py`, a free test that runs the real rules on every case as if the AI read it perfectly (leaks must be 0), and `test_live_actions.py` (34 triage calls, estimate 0.16 to 0.65 USD, likely 0.32; not run yet). The per-action Settings switches are still to do.

## Held-out case H4 relabelled to high priority (2026-12-22)

- H4 ("The parcel for order #55120 shows as delivered but I never received it") was labelled medium. The live run for BR-27 A6 gave `high` on triage v8, and the same on v7 and on repeated runs (4 of 4), so the prompt change did not cause it.
- A parcel marked delivered but missing is a real loss to the customer, so high is the right priority. The label, the table in `docs/assignment-scoring.md` and nothing else changed; the expected outcome (Needs a lead, nobody has capacity) is the same.
- The test cleanup now clears `similar_ticket_id` links before deleting the temporary tickets (H1 errored because later cases pointed at it).

## BR-27 step A2: password reset (branch br-27-actions)

- **Forgot password and Reset password are customer pages, not AI actions.** `POST /api/auth/forgot-password` and `POST /api/auth/reset-password` are public. The AI never resets anything and no ticket triggers an email (a ticket can be typed in someone else's name; only the page can start a reset). The pages are always available; the lead's `password_reset` switch (Settings, default on in development and off elsewhere) controls only the AI reply.
- **No account leak.** The answer to a request is always the same sentence. Unknown, inactive, non-customer and email-less accounts, a per-account limit (3 emails an hour) and a failed send are all silent. Per address: 5 requests per 10 minutes, then 429, and 10 reset attempts per 10 minutes.
- **Token:** `secrets.token_urlsafe(32)`, 30 minutes, single use, only its SHA-256 in `password_resets`. A new request cancels the older links. Using it is one atomic UPDATE (two clicks at once: one wins), needs an active customer account, validates the new password (8 to 128 characters) before touching the token, deletes every session of the account, clears its login lock, writes `password_reset_completed` with the username, and does not sign anyone in.
- **Email:** new `outbox.deliver_notice` (migration 019: `outbox.kind`, nullable `reply_id` and `ticket_id`; the one-row-per-reply rule is now a filtered unique index). Reply sending is unchanged. In production the stored copy hides the link (`token=[hidden]`) so the ops lead cannot read a working reset link in the Outbox; in development the lead sees it (Outbox > Customer notices) and the Forgot password page shows "Demo: open the reset link". That demo link does reveal that the account exists, in development only.
- **AI side (`action_intent = password_reset`):** a fixed message (not written by the AI, no call, no cost) tells the customer to use Forgot password on the sign-in page. It runs through the same checks, hold, cancel, audit and Yes/No as any auto-reply. The blocked-topic list lets "reset my password", "forgot my password" and "change my password" through for this intent; "locked out", "hacked", "change my email" and the money words still send it to a person.
- **Evals:** A25 and A26 in `action_dataset.json` now expect an automatic reply. No prompt changed, so no live run was needed.

## BR-27 step A3: pause or cancel AI Pro (branch br-27-actions)

- **Only the customer's click changes the plan.** The AI recognises a `plan_change` ticket; code reads that ticket's customer's own plan (`plan_reply.lookup`, audited `plan_lookup`, filtered by customer in SQL); a fixed message (no AI call, no cost) tells them to choose on Lumo. The offer is a `pending_actions` row (`proposed`); the card appears on the customer's ticket only after the reply was actually sent (held, cancelled or edited replies show no card).
- **Routes (customers only, owner-checked, other customers get 404):** `POST /api/portal/actions/{id}/confirm|decline|undo` and the self-service `POST /api/portal/plan/change` for the Account page. An offer is claimed in one UPDATE (works once) and the subscription change is one guarded UPDATE (`status='active'` and the customer's own row), so two clicks at once change the plan once. If the plan changed after the offer, nothing is done and the offer is expired.
- **Pause** is 30 days (`paused`, `paused_until`); **cancel** is `cancelling` and the plan ends at its renewal date, which is not changed. Nothing is refunded, charged or invoiced. **Undo** returns the plan to active for 24 hours. Offers expire after 7 days (checked when used). The customer chooses the button; a keyword (pause or cancel in the ticket words) only highlights one. No prompt changed, so no live eval was needed; A27 and A28 in the labelled set already read `plan_change` correctly.
- **Always a person:** no plan, a plan already paused, cancelling or cancelled, more than one active plan, no account on the ticket, refund, dispute or charge wording, "cancel/close/delete my account" (only "cancel my subscription" is let through for this intent), negative sentiment, high priority, low confidence, not English, an injection hint, a reopened ticket.
- **Self-service from the Account page** uses the same rules and routes' logic (ticket-less `pending_actions` row, migration 020 makes `ticket_id` nullable) with at most 10 changes a day. The `plan_change` switch (Settings, lead only, default on in development and off elsewhere) controls only the AI offer: neither the Account page nor an offer already made depends on it.
- **After a confirm** the ticket stays "Waiting on customer" until "Yes, solved" or auto-close. The customer gets a short email notice (`outbox.deliver_notice`, kind `plan_notice`) on a change and on an undo; the ops ticket page shows a read-only "Customer action" list and nobody on the team can confirm for the customer.
- **Display only:** billing is a mock. Nothing resumes a paused plan when `paused_until` passes and nothing ends a cancelling plan on its date; the dates are shown to the customer and no job acts on them.

## BR-27 step A4: change the delivery address (branch br-27-actions)

- **The address is typed into a Lumo form by the customer and written straight to their own order.** It never passes through the AI, a ticket reply, the audit log, a notice email, any ops screen or any read API (`orders` lists never select it; the form always starts empty). Audit rows and `pending_actions.params` hold only the order number and the action id. The change is one guarded UPDATE (`customer_id` and `status IN ('placed','packed')`), so a shipped order is never changed and two clicks change it once.
- **AI side:** `action_intent = address_change` gets a fixed reply (no AI call, no cost) only when code finds the customer's own order (named number or the only order) and it is `placed` or `packed`. Shipped, out for delivery, delivered, delayed, lost, returned, several orders and none named, another customer's number, refund or money wording, negative sentiment, high priority, low confidence, not English and a reopened ticket all go to a person. The offer is a `change_address` row in `pending_actions`; the card shows on the ticket only after the reply was sent.
- **Password re-entry** is required to confirm (offer or Orders page): changing where an order goes is the classic account-takeover step. Five wrong passwords lock only that step for 5 minutes (429); each failure is audited without the typed text.
- **Limits:** an order may be changed twice (an undone change counts), a customer three times a day (429/409 with plain words). Offers expire after 7 days. Undo works for 24 hours, only while the order has not shipped; a later change of the same order ends the undo of the earlier one because the stored previous address is replaced.
- **Migration 021 (additive):** `orders.previous_shipping_address`, kept only for Undo. A notice email (kind `address_notice`, `address_actions.py` joins the caller pin) tells the customer on a change and on an undo, without the address.
- **Switch:** `address_change` (Settings, lead only) controls only the AI offer; the Orders-page form and offers already made do not depend on it.
- **Known gap, follow-up:** a customer can still type their new address into the ticket text. That text reaches triage like any ticket text and `redact_pii` does not mask street addresses. The fixed reply asks them not to. Address masking in `security/redaction.py` is a follow-up.
- No prompt changed, so no live eval was run; six free-only cases (A41 to A45 and the shipped A29) cover the rules in the free test.

## BR-27 step A5: resend an invoice (branch br-27-actions)

- **The copy goes only to the email on the customer's own account**, never to an address typed in a ticket, and the confirm step shows it masked (`j***@example.com`). The AI never sees an invoice amount or an email; the reply is fixed text (no AI call, no cost) and the offer (`pending_actions.kind = 'resend_invoice'`) holds only the invoice number. Only the customer's click on Lumo sends it (`invoice_actions.py` is the fourth caller allowed to use `outbox.deliver_notice`; the pin test lists it).
- **Finding the invoice (code, ownership-checked in SQL, audited):** an `INV-` number in the ticket, else the one order named (its invoice), else the account's only invoice. More than one invoice or order named, none found, someone else's number (same neutral answer as unknown) and an account without email go to a person.
- **Always a person:** wording about the invoice itself or money: wrong, incorrect, mistake, error, duplicate, VAT, tax, payment, paid, declined, company name, billing address; and the existing blocked topics (refund, dispute, charged twice...), negative sentiment, high priority, low confidence, not English, an injection hint, a reopened ticket.
- **Limits:** 3 copies of one invoice and 10 copies per customer per UTC day (429). Offers expire after 7 days. **No undo**: an email cannot be recalled, and the confirm step says so. A failed email send answers 502 and frees the offer without counting against the limits.
- **Migration 022 (additive, widening only):** the `pending_actions.kind` CHECK also allows `resend_invoice`; `main` never writes that kind, so it keeps working on the same database.
- **Switch:** `invoice_resend` (Settings, lead only) controls only the AI offer; the Account-page button and an offer already made do not depend on it. No prompt changed (triage v8 already had the `invoice_resend` intent), so no live eval was run; eight free-only cases (A46 to A53) cover the rules in the free test. The mock invoice copy is plain text with number, date, description and amount (no PDF).

## BR-27 Phase A browser-test fixes (branch br-27-actions)

- **Daily limit:** the per-customer limit of 3 automatic replies a day now counts only AI-written replies. Fixed action replies (password, plan, address, invoice; no AI, no cost) are exempt from the check and from the count, because each has its own limits. The order status reply is written by the AI, so it still counts.
- **Order status switch:** a fifth lead switch, `order_status`, controls only the AI order reply (default on in development, off elsewhere).
- **Confirming solves the ticket (changes the earlier "stays Waiting on customer" decision):** when the customer confirms a plan, address or invoice action offered on a waiting ticket, it is resolved by the customer, audited as `ticket_solved_by_action` ("Solved: the customer confirmed the change"), instead of waiting for "Yes, solved" or the auto-close. Declining, and Account-page actions with no ticket, change no ticket status. The customer can still reopen it.
- **Wording:** fixed replies say "Choose below ..." (the card sits under the reply); Lumo's ticket-received and help text describes what is handled straight away; the Agent steps list shows plain words for the lookup and action audit rows; the Outbox labels each notice by kind and tells a specialist where notices are.
- **Lumo Account layout:** the invoice confirm box spans the full row under the invoice, and closes after a successful send.

## Merge of br-27-actions into main (2026-12-23)

- Migrations: the branch keeps 017 to 022 (they shipped first on dev); the reopen-notes migration is 023. The dev and test `schema_migrations` rows were renamed from 017 to 023 in one transaction (the runner tracks by file name; the checksum is unchanged), so nothing re-ran.
- Fixed action replies (password, plan, address, invoice) and the off-topic reply use the same hold and instant-send path (hold 0 sends at once), are marked `replies.fixed`, stay exempt from the 3-a-day AI limit (order status still counts), and are signed "Lumo Support team" by `auto_send` before they are stored.
- The reopen follow-up applies only to informational replies: a ticket whose intent is an order, password, plan, address or invoice action goes to a person with a draft (`reopen_flow.ACTION`). Every reopen note is kept.
- `assign_examples` stays at the branch's v3. Its "Other" example still shows the lead and is overruled by the code (every specialist covers "other"); a v4 correcting that example is postponed: the code override is enough for the demo.

## Phase A2, action 1: warranty lookup (branch feature/self-service-2)

- **What it does:** a customer who asks whether their glasses are under warranty (a ticket, or the live chat) gets a fixed reply built from their own orders: delivered on a date, the 1-year limited warranty covers manufacturing faults until that date plus one year; not delivered yet, the warranty starts on delivery (with the expected date when there is one); several orders are listed each. The AI writes none of it and every date is computed in `warranty_reply.py`. Read-only: no order changes, no money, nothing sent by the lookup. The Orders page shows "Warranty until" on delivered orders, whatever the switch says.
- **Always a person:** no order on a ticket's account, a named order that is not the customer's, a lost or returned order, a delivered order with no delivery date, a warranty that has already ended, more than five orders. In the live chat the same cases give the plain hand-over message (no order: a fixed message that offers Talk to our team).
- **Damage:** when the message mentions drops, water or damage, the reply adds the warranty article's sentence that a person looks at it. A 29 February delivery ends on 28 February.
- **Switch:** "Warranty lookup" in Settings, **off by default even in development** (`action_settings.DEFAULT_OFF`). With it off the ticket is handled exactly as before (the intent is ignored, no lookup row is written).
- **AI side:** `action_intent` gains `warranty_lookup` (static triage schema), new prompts `triage` v9 and `chat_classify` v2 (v8 and v1 are kept), migration 026 widens the check constraint on `tickets.action_intent` by one value. A prompt change is unverified until a live eval is run (with approval and a cost estimate).
- **Help article:** `warranty.md` now says the warranty is 1 year from delivery (the reply states it). The Documents table is refreshed with `db\load_help_articles.py`.

## Live chat: one-click "Create a ticket" (branch feat/create-ticket)

- **What changed:** the chat's "Talk to our team" button is now "Create a ticket". One click creates one ticket from the chat with the existing hand-over code (the transcript goes to the AI as context, same triage, assignment and team routing); the chat then shows "Ticket #N created – our team will reply by email and in your tickets" with a link to that ticket (`/tickets/N`). The API route (`/api/portal/chat/sessions/{id}/handoff`), the audit action (`live_chat_handed_off`) and the ticket's "Came from live chat" reason are unchanged.
- **One ticket per chat:** pressing the button again returns the same ticket and creates nothing; a refused click (daily ticket limit) changes nothing.
- **Wording:** every customer-facing line that offered "our team" now offers Create a ticket (the fixed hand-over message, the no-order warranty message, the chat greeting). The ops page note says the customer pressed Create a ticket. The AI-facing transcript heading (`chat_transcript.HEAD`) is unchanged.

## AI photo damage check (branch feat/photo-damage-check)

- **What it does:** a customer sends a photo of damaged glasses in the live chat (or on the raise-a-ticket form). The AI looks at it once, and the customer gets what it sees plus the warranty status from their own order, then the Create a ticket button. No ticket is made by the check itself; the photo and assessment follow the ticket when the customer clicks.
- **Reply built in code:** the AI only fills a closed JSON form (strict tool). The customer text is built from fixed lines (2 or 3 variants per case) and cleaned phrases, so it can never say "not covered", "denied" or anything about refunds; a guard checks every reply and the existing reviewer checks it against the assessment and warranty record. A hold gives the plain hand-over message.
- **On a ticket form:** the assessment runs in the background and the reply is an ordinary pending draft a person approves; nothing is sent.
- **Privacy:** needs the "Let our AI look at this photo" tick (remembered per chat session). The picture is resized to 1568 px and re-encoded (EXIF/GPS dropped) before the AI or the disk sees it. Type comes from the bytes (JPEG, PNG, WebP; 5 MB). Files live under `data/uploads/` (git-ignored); the database holds only path, size, type and checksum. Served only to the owner, or to staff once the photo is on a ticket.
- **Limits:** 3 photo checks per customer per UTC day (unusable photos count); at the limit the photo is kept, no AI call, Create a ticket is offered. Poor or non-glasses photos get 2 retries per chat, then the hand-over. Photo replies do not use the 3 automatic chat answers.
- **Switch:** "Photo damage check", off by default; the chat path also needs live chat on.
- **Staff side:** photo beside an AI assessment card; only the ticket's assignee or the lead may Confirm or Override (audited, records a decision only, no refund or order effect). Analytics shows a Photo checks tile from the view `photo_check_stats_v`.
- **Migration 027** adds `damage_photos`, `photo_assessments`, `chat_messages.photo_id`, `chat_sessions.photo_consent` and the view.

## AI Health page (branch feat/ai-health)

- **What:** `GET /api/ai-health` and `/api/ai-health/examples`, page "AI Health" under INSIGHTS for both ops roles. Quality, efficiency and safety numbers per period (today, 7 days, 30 days, UTC) against the previous period, traffic lights, a split by prompt version, grouped hold and hand-off reasons, and a drill-down to tickets.
- **Migration 028 (additive):** `replies.ai_original_draft`, `api_usage.ticket_id`, `api_usage.chat_session_id` (all NULL for old rows) and three indexes. No grants to `opspilot_ro`.
- **Attribution:** `usage_tracking/usage_context.py` holds the ticket or chat id in a context variable that the usage logger reads. The AI requests themselves are unchanged (tested).
- **Edit rate:** compares the sent text with `ai_original_draft`. Counted as edited or rejected when different. Sites that save the original: agent draft, reviewer hold, live-chat hand-off draft, photo draft, auto-send hold (not for fixed text). Not saved at `main.add_reply` (draft from documents): it is text a person chose and cannot be told apart from AI text.
- **Small numbers:** a tile below `MIN_SAMPLE` (10) is hidden and named in a "Waiting for more data: ..." line under its section; it appears by itself once it has enough cases. A previous period below the minimum shows "Previous period too small to compare" instead of a change. There are no trend lines. Hold reasons ignore negated phrases ("promises nothing") before grouping.
- **Thresholds:** one file, `ai_health_config.py` (hold rate amber above 15%, red above 25%; edit rate amber above 40%, red above 60%).
- **Not measured:** drafts written before 028, retries made inside the SDK, `add_reply` drafts, early chat hand-offs that did not record the `chat_classify` version (shown as "unknown").
- **Caching:** the draft loop's system block is marked for caching (tools plus system about 1,440 tokens; Sonnet 5.5 minimum is 512). Measured with the free count_tokens endpoint: other system prompts are 240 to 960 tokens; they are not marked because reuse within the cache lifetime is not guaranteed and a cache write costs more than a plain read.
