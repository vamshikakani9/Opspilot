# Decisions

A short record of decisions that change how OpsPilot behaves. Newest first. Each entry says what was decided, why, and what it affects.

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
