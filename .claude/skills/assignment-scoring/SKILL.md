---
name: assignment-scoring
description: Change or explain how OpsPilot assigns tickets to ops users (hard rules, points, tie-break, Needs a lead). Use when changing a weight or rule, adding a category or an ops user, or when asked why a ticket went to someone.
---

# Assignment scoring

The rules, the points table and worked examples are in `docs/assignment-scoring.md`: read it first, it is the source of truth. The code is `backend/app/assignment.py`.

1. To explain a result: run `assignment.decide(assignment.load_roster(), assignment.TicketFacts(category, priority, resolver_id))`; its reason shows every factor and the total.
2. To change a weight or rule: follow "Changing a weight or a rule" at the end of the document. The few-shot file `backend/prompts/assign_examples/v1.md` is a released prompt version: add `v2` and switch `manifest.json` (see skill `new-prompt-version`), and update `evaluations/tests/evaluation/assignment_cases.json` and the brief in the same commit.
3. To add a category or an ops user: new migration (never edit 010), update `db/seed_demo_team.py`, the document and the cases file.
4. Check: `cd evaluations; ..\.venv\Scripts\python -m pytest -m assignment`.

Never let Claude's choice skip the hard rules, and never give the assignment code a way to send or approve a reply.
