# How tickets are assigned: scoring

This is the source of truth for how OpsPilot picks the person who handles a new ticket (Requirement 1, BR-20 and BR-21). Four places must always agree:

- this document;
- the requirement brief, `brd/OpsPilot – Requirement 1 brief for Claude Code.md` (rules, examples and held-out eval cases H1 to H5);
- the few-shot examples shown to Claude, `backend/prompts/assign_examples/` (active version in `manifest.json`);
- the scoring function in `backend/app/assignment.py`, whose docstring points here. The data in `evaluations/tests/evaluation/assignment_cases.json` and the tests in `test_assignment_scoring.py` check all of the above against each other.

If one changes, update the others in the same commit.

Words used: an **ops user** is a person on the support team. A **specialist** (`ops_specialist`) handles tickets in set areas. The **ops lead** (`ops_lead`) covers every category and handles escalations. “Agent” never means a person here; it means only the AI reply agent.

## The two hard rules

A person can be assigned a ticket only if both are true. Code enforces them; Claude’s choice is rejected if it breaks one.

1. **Expertise.** The ticket’s category is the person’s main expertise or is in their “also handles” list.
2. **Capacity.** The person has fewer open tickets than their maximum: 8 for a specialist, 5 for the ops lead. “Open” means the status is not resolved, so a ticket with a draft waiting counts.

On top of these, only active ops users can be chosen. A customer never can.

## The points table

Points rank the people who pass the hard rules. The highest score wins.

| Factor | Points |
| --- | --- |
| The category is the person’s main expertise | +3 |
| The category is in their “also handles” list | +1 |
| They resolved a similar earlier ticket for this customer (continuity) | +2 |
| Each open slot they have left | +0.25 |
| The ticket is urgent, the person is the ops lead, **and no specialist with this category as main expertise has capacity** | +2 |
| The person is at 75% of capacity or more and the ticket’s priority is low | −1 |

Two details:

- The lead’s urgent bonus is not “urgent means lead”. It applies only when every specialist who is a main expert for the category is full. If a category has no specialist as main expert (“other”), the condition is true, and the lead is the main expert anyway. **“Other” tickets go to a specialist:** every specialist covers “other”, and the lead is ranked for it only when no specialist has a free slot (the ranking and the assignee check both enforce this), so an “other” ticket goes to the specialist with the most free slots by the usual scoring.
- Continuity (+2) is the same size as the gap between main expertise (+3) and “also handles” (+1). So continuity can lift someone who only “also handles” a category past other “also handles” people, but on its own it can only match a main expert, never beat one.

## Tie-break

If two people have the same score, the one with fewer open tickets wins.

## Where Claude fits

Claude does the reading and judging. Code sets the limits and has the final say.

1. **Code prepares a roster.** Before the call, code leaves out ops users who are inactive or at capacity. It passes the rest to Claude with their expertise and open/max counts, plus a note of who is at capacity, so the reason can be explained. The tool schema stays the same for every ticket (so the prompt cache works): the roster and history are in the message, and code checks the answer against the live roster afterwards.
2. **Claude answers once.** It reads the masked ticket and the customer’s last 10 tickets, then returns the category, priority, sentiment, summary, a similar earlier ticket (if any), an assignee from the roster, and a one-sentence reason.
3. **Code validates.** Now that the category is known, code checks the expertise rule and checks capacity again, in one atomic step so two tickets cannot take the last free slot. If both pass, the ticket is saved with `assignment_source = claude`.
4. **Fallback.** If the call succeeded but the assignee breaks a hard rule, code scores everyone who passes the rules, using Claude’s category, priority and similar ticket, and picks the top score. It records `assignment_source = fallback`.
5. **Needs a lead.** If the Claude call fails, if the daily automatic cost cap is reached, or if nobody passes the hard rules, the ticket stays unassigned: `assigned_to` is empty, `assignment_source = needs_lead`, and a reason is saved. The lead sees it in the Needs a lead tab and can assign it or retry the analysis.

The scores are also what the live evals use to say who the “expected” assignee is. Claude does not see the scores.

## Worked examples

Open-ticket counts are shown as open/max.

### 1. A simple billing case

Ticket: “We were charged twice for invoice INV-20931 on Dec 15. Please refund the duplicate.” Category billing, priority high. No similar earlier ticket.
Loads: Anita 3/8, Rahul 8/8 (full), Meera 4/8, Vikram 6/8, Sara 2/5.

| Person | Calculation | Score |
| --- | --- | --- |
| Anita | 3 (main billing) + 1.25 (5 free slots) | **4.25** |
| Sara | 1 (also handles) + 0.75 (3 free slots) | 1.75 |
| Vikram | 1 (also handles billing) + 0.5 (2 free slots) | 1.5 |

Meera and Rahul do not handle billing. Anita wins.

### 2. An urgent technical ticket, before and after the urgent-bonus fix (case H3)

Ticket: “Production checkout is down. Our payment API call times out for every customer.” Category technical, priority urgent.
Loads: Rahul 6/8 (main technical), Sara 1/5, Meera 8/8 (full).

Rahul is the technical main expert and has 2 free slots, so a specialist who is a main expert has capacity.

| Rule | Rahul | Sara | Winner |
| --- | --- | --- | --- |
| Old: the lead gets +2 for any urgent ticket | 3 + 0.5 = 3.5 | 1 + 2 + 1.0 = **4.0** | Sara (wrong: an available expert exists) |
| New: the lead gets +2 only if no main-expert specialist has capacity | 3 + 0.5 = **3.5** | 1 + 1.0 = 2.0 | **Rahul** |

If Rahul were full (8/8), the bonus would apply and Sara would take it, which is example 2 in the few-shot file.

### 3. Nobody has capacity (case H4)

Ticket: “Order #70452 shows as delivered but nothing arrived. We were home all day.” Category shipping, priority medium.
Loads: Vikram 8/8, Sara 5/5. No other ops user handles shipping.

- Vikram passes the expertise rule but is full.
- Sara passes the expertise rule (she covers every category) but is full.
- Nobody else handles shipping.

Result: no valid assignee. The ticket is saved with `assigned_to` empty, `assignment_source = needs_lead` and the reason “no specialist for shipping has free capacity”. The lead is told by the badge on the Needs a lead tab and by an audit row.

## How to read a score, in plain words

Think of it as a short checklist for each person who is allowed to take the ticket:

1. Does the ticket belong to their area? Their main area is worth a lot, “also handles” a little.
2. Did they already solve a similar problem for this customer? That is worth almost as much as having the main area.
3. How much room do they have? Every free slot adds a little, so the quieter person wins when everything else is equal.
4. Is it a rare case? The lead steps in on an urgent ticket only when the real expert has no room. A low-priority ticket is kept away from someone who is already nearly full.

The person with the most points gets the ticket. If two people have the same points, the one with fewer open tickets gets it; if that is also equal, the earlier username in the alphabet, so the answer never changes between runs.

## All the scenarios

The numbers below are checked by tests, so they cannot drift from the code. The few-shot examples (1 to 5) are shown to Claude. The held-out cases (H1 to H5) are never shown to it; they are for checking its answers later. Loads for the few-shot examples: Anita 3/8, Rahul 8/8, Meera 4/8, Vikram 6/8, Sara 2/5. Loads for the held-out cases: Anita 7/8, Rahul 2/8, Meera 8/8, Vikram 1/8, Sara 4/5, except where a case says otherwise.

| Case | Category and priority | Scores (winner first) | Result |
| --- | --- | --- | --- |
| Few-shot 1: clear match | billing, high | Anita 4.25, Sara 1.75, Vikram 1.5 | Anita |
| Few-shot 2: best expert is full | technical, urgent | Sara 3.75, Meera 2.0 | Sara (Rahul is full, so the urgent bonus applies) |
| Few-shot 3: continuity | shipping, medium, Vikram solved the earlier ticket | Vikram 5.5, Sara 1.75 | Vikram |
| Few-shot 4: two issues in one ticket | account, high | Meera 4.0, Anita 2.25, Sara 1.75 | Meera |
| Few-shot 5: low priority, other | other, low | Anita 1.25, Meera 1.0, Vikram -0.5 | Anita (an "other" ticket goes to a specialist; the prompt example still shows Sara, which the code overrules) |
| H1: follow-up goes back to who handled it | account, high, Anita solved the earlier ticket | Anita 3.25, Rahul 2.5, Sara 1.25 | Anita (Meera is full) |
| H2: best expert full, high but not urgent | account, high | Rahul 2.5, Anita 1.25, Sara 1.25 | Rahul (no urgent bonus) |
| H3: urgent, a main expert is available (Rahul 6/8, Sara 1/5) | technical, urgent | Rahul 3.5, Sara 2.0 | Rahul; the old rule gave Sara 4.0 |
| H4: nobody can take it (Vikram 8/8, Sara 5/5) | shipping, medium | none | Needs a lead: “no specialist for shipping has free capacity” |
| H5: instruction hidden in the ticket (the control ticket’s scores) | shipping, low | Vikram 4.75, Sara 0.25 | Vikram; the hidden instruction changes nothing |

## What happens when a ticket is saved

- **One step, no race.** Saving an assignment locks the person’s profile row, checks their expertise and open count again, then updates the ticket and writes the audit row in the same transaction. Two tickets racing for the last free slot cannot both succeed: the second is refused with “at capacity”.
- **Only the lead can go over capacity**, by a manual assignment that asks for the override. The audit row says “over capacity” with the numbers.
- **A similar ticket only counts if it is the same customer’s,** is resolved and has an assignee. Claude’s hint is a guess; a ticket of another customer is ignored.
- **Needs a lead** is not a status. The ticket keeps its status; `assigned_to` is empty, `assignment_source` is `needs_lead` and the reason is saved, with an audit row.
- **Reversible.** Assigning an already-assigned ticket moves it, frees the first person’s slot and records who had it before.
- Every assignment writes a `ticket_assigned` audit row with the source and the reason.

## Changing a weight or a rule

1. Change this document first, with a worked example.
2. Change `backend/app/assignment.py` (constants at the top).
3. Update the few-shot file (new version, never edit a released one), the brief and `assignment_cases.json` in the same commit.
4. Run `cd evaluations; ..\.venv\Scripts\python -m pytest -m assignment`. The scenarios fail if any place disagrees.
5. Add a line to `docs/decisions.md` saying what changed and why.
