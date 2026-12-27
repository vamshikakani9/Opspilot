# Roadmap to 90%: phases A to G

Status: draft on branch `br-27-actions` (worked on in the separate worktree `Opspilot-br27`, so the main folder stays on `main` for the demo). Phase A is planned in detail below; B to G are recorded as specified by the product owner, not yet planned.

Principle for every phase: the AI works out what the customer needs and proposes; code checks ownership and policy and performs it; anything that changes data needs the customer's click on the Lumo site; every lookup and action is audited; no refunds, ever. Both existing demo workflows (an action ticket approved by a person, an informational ticket auto-replied after the hold) must keep working at the end of every phase.

| Phase | Subject | Status |
|---|---|---|
| A | BR-27 action tools: mock Lumo data, order status, password reset, pause or cancel AI Pro, address change, invoice resend | Plan approved; order A1, A6, then A2 to A5 |
| B | BR-28 graduated auto-approval of drafts (see below) | Specified, not planned |
| C | BR-29 informational billing and account questions for signed-in customers (see below) | Specified, not planned |
| D | BR-30 live "Ask Lumo support" on the website (see below) | Specified, not planned |
| E | One AI follow-up attempt when a customer reopens with a note (see below) | Specified, not planned |
| F | BR-31 knowledge-gap loop (see below) | Specified, not planned |
| G | Automation dashboard for the lead (see below) | Specified, not planned |

## Phase A: BR-27 action tools

Goal: tickets that today always go to a person because they are about an order, a plan, an invoice or a sign-in problem can be answered, or acted on with the customer's own click, using real stored data instead of help articles.

1. **Mock Lumo data** (one migration, seed in development only): `orders`, `subscriptions`, `invoices`, with demo customers covering shipped, packed, delayed and delivered orders and an active AI Pro; each new sign-up gets one packed order, one active AI Pro and two invoices. The analytics read-only user gets no access except aggregate-safe columns, if any.
2. **Five actions** (code functions; the AI only proposes): order status (read), password reset (self-service, single-use hashed token, 30 minutes, mock email to the Outbox, no enumeration, rate-limited), pause or cancel AI Pro (customer's click, 24-hour undo, no money movement), change delivery address (only while placed or packed, the AI never sees the address), resend invoice (own invoices only, to the account email).
3. **AI side**: triage gains an action intent (`order_status`, `password_reset`, `plan_change`, `address_change`, `invoice_resend`, `none`) in a new prompt version; ownership-checked tools on the auto-reply path; "always a person" cases (delayed, lost or returned order, address change after shipping, refund or money words, negative sentiment, several orders and none named, low confidence, already reopened); replies use only stored data and help articles.
4. **Lumo website**: Track order page, Account page, confirmation cards in the ticket conversation, Forgot password and reset pages.
5. **OpsPilot UI**: lookups, proposals and customer actions shown in the AI reply card checks; one lead switch per action in Settings (on in development, off otherwise).
6. **Tests and evals**: ownership for every action, not found, every "always a person" case, token rules, undo window, audit rows, Lumo pages; a labelled eval set for action intents with cross-customer leakage required to be 0. Live runs only with approval and a cost estimate first.

Decisions (approved): sample orders, plan and invoices on sign-up only when `ENV=development`; reset and invoice emails use a new `outbox.deliver_notice` (a `kind` column, optional reply and ticket links), called only from customer-click routes, and the test that pins Outbox callers is extended; after a customer's action the ticket stays "Waiting on customer" until "Yes, solved" or auto-close; the Forgot password page is always available and the per-action switches control only the AI proposals and the card actions; migrations are additive only (new tables, nullable columns) so `main` keeps working on the same dev database; live runs need an estimate and a yes.

Step order: A1 data, migration, read views and `get_order_status`; A6 AI side (triage action intent, lookup tools, checks, eval set); A2 password reset; A3 pause or cancel; A4 address change; A5 invoice resend. Each step ends with tests, a verify and a stop for approval before its commit.

## Phase B: BR-28 graduated auto-approval of drafts

A per-category lead switch (default off) lets a draft with high confidence and passing checks send after the hold without approval. A 10% random QA sample goes to a lead Review queue. A category switches off automatically if its reopen rate passes a configured threshold.

## Phase C: BR-29 informational billing and account questions

Unblock informational billing and account questions for signed-in portal customers, backed by an eval. Refunds and disputes stay blocked.

## Phase D: BR-30 live "Ask Lumo support"

Live "Ask Lumo support" on the website: streaming AI answers from the help articles with sources, prompt caching, daily caps per visitor and overall, no account data. "Didn't help? Raise a ticket" carries the conversation into the ticket.

## Phase E: one AI follow-up on reopen

One AI follow-up attempt when a customer reopens with a note, only if the ticket is still informational and not negative, and never twice; otherwise a person.

## Phase F: BR-31 knowledge-gap loop

A batch job (Message Batches API) groups blocked and unanswered questions and drafts help articles for the lead to approve or reject on a Knowledge gaps page. Approved articles go into Documents.

## Phase G: automation dashboard

For the lead: touchless rate, reopen rate, "Yes, solved" rate, escalations by reason, cost per ticket and category, trends and kill switches. Every number shows its source.

## Phase A2: more self-service actions (approved order)

1. Warranty lookup (small, read-only): built on `feature/self-service-2`.
2. Change account email (medium): the customer confirms from a link sent to the new address.
3. Request a return (medium): creates a return request and sends instructions; the refund decision stays with a person.

Each action is built, tested, committed, browser-tested and merged before the next one starts. Every new switch is off by default.

## Out of scope for now

The email channel (BR-25), other languages, reading attachments, refund actions.
