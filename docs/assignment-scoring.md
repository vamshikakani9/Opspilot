# How tickets are assigned: scoring

This is the source of truth for how OpsPilot picks the person who handles a new ticket (Requirement 1, BR-20 and BR-21). Four places must always agree:

- this document;
- the requirement brief, `brd/OpsPilot – Requirement 1 brief for Claude Code.md` (rules, examples and held-out eval cases H1 to H5);
- the few-shot examples shown to Claude, `backend/prompts/assign_examples/v1.md`;
- the scoring function in `backend/app/assignment.py` (built in Step 2), whose docstring points here.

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

- The lead’s urgent bonus is not “urgent means lead”. It applies only when every specialist who is a main expert for the category is full. If a category has no specialist as main expert (“other”), the condition is true, and the lead is the main expert anyway.
- Continuity (+2) is the same size as the gap between main expertise (+3) and “also handles” (+1). So continuity can lift someone who only “also handles” a category past other “also handles” people, but on its own it can only match a main expert, never beat one.

## Tie-break

If two people have the same score, the one with fewer open tickets wins.

## Where Claude fits

Claude does the reading and judging. Code sets the limits and has the final say.

1. **Code prepares a roster.** Before the call, code leaves out ops users who are inactive or at capacity. It passes the rest to Claude with their expertise and open/max counts, plus a note of who is at capacity, so the reason can be explained. The assignee choices in the tool schema list only people on that roster.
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
