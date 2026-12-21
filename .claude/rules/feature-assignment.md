---
paths:
  - "backend/app/assignment.py"
  - "backend/app/auto_assign.py"
  - "backend/app/cost_cap.py"
  - "docs/assignment-scoring.md"
  - "db/seed_demo_team.py"
  - "backend/prompts/assign_examples/**"
---

# Assignment (Requirement 1, BR-20 to BR-23)

Source of truth for every rule and number: `docs/assignment-scoring.md`. Skill: `assignment-scoring`.

- Claude may assign a ticket but can never send or approve. Every assignment is audited (`ticket_assigned`, `needs_lead`) and reversible (assigning again moves it and records who had it).
- Hard rules are enforced in code, never trusted to Claude: active ops user, category covered, free capacity. A customer is never assignable. Nobody is pushed over capacity by the system; only a manual assignment by the lead may override it, and it is audited as such.
- The capacity check and the update are one transaction that locks the person's `ops_profiles` row (`assignment.assign`). Never replace it with a read-then-write.
- Open means status is not `resolved`, so a pending draft counts. Needs a lead is `assigned_to` NULL with `assignment_source='needs_lead'`, not a status.
- A similar earlier ticket scores only if it is resolved, assigned and the same customer's (`continuity_resolver`); a hint naming another customer's ticket is ignored.
- Changing a weight or rule: update the doc, `assignment.py`, `assign_examples` (new version), the brief and `assignment_cases.json` in one commit and run `pytest -m assignment`. Log it in `docs/decisions.md`.
- `ops_profiles` and `ops_expertise` are never granted to `opspilot_ro` (tested). Seed data in `db/seed_demo_team.py` is DEMO ONLY and refuses unless `ENV=development`.
- Claude's answer is a suggestion: `auto_assign.settle` re-validates it (roster, hard rules, same-customer similar ticket), falls back to the ranking, else Needs a lead. Re-analysis never moves an assigned ticket. Never put the roster, history or an enum into the tool schema or system block: they stay in the user message so the prompt cache holds.
- The daily cap (UTC day, `DAILY_AUTO_COST_CAP_USD`) covers `auto_triage` only; several tickets created in the same second can overshoot it by a few calls.
- "Agent" never means a person: use ops user, specialist, ops lead, assignee.
