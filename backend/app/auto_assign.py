"""Turns Claude's suggested assignee into a saved assignment, or a fallback, or Needs a lead (BR-21).

Claude only suggests. Code re-checks every hard rule (assignment.validate) and saves atomically (assignment.assign);
Claude can never send or approve anything.
"""
import logging

from security import redaction

from . import assignment, db

log = logging.getLogger("opspilot.assign")


def _rule_reason(why: str, category: str, cand) -> str:
    """Writes the plain-words reason for a rule-based choice (no scores, no AI wording); "Other" says it goes to the specialist with the most free slots."""
    name = (cand.person.display_name or cand.person.username).split()[0].capitalize()
    base = (f"Assigned by the rules: 'Other' goes to the specialist with the most free slots ({name}, {cand.person.free} free)." if category == "other"
            else f"Assigned by the rules: {name} fits best and has {cand.person.free} free ({'slot' if cand.person.free == 1 else 'slots'}).")
    return base if why in ("", "invalid") else f"{why}{base}"


def _similar_id(value, ticket_id: int, email: str) -> int | None:
    """Keeps Claude's similar-ticket hint only if it is a different ticket of the same customer; anything else is dropped."""
    if isinstance(value, bool) or not isinstance(value, int) or value == ticket_id:
        return None
    rows = db.query("SELECT 1 AS x FROM tickets WHERE id=? AND LOWER(customer_email)=LOWER(?)", (value, email))
    return value if rows else None


def settle(ticket_id: int, result: dict, pv: str) -> None:
    """Assigns the ticket from Claude's answer; never raises, so a failure cannot lose the saved analysis.
    A crash sends the ticket to Needs a lead with the reason 'assignment failed'."""
    try:
        _settle(ticket_id, result, pv)
    except Exception as e:  # noqa: BLE001
        log.warning("assignment of ticket %s failed: %s: %s", ticket_id, type(e).__name__, e)
        try:
            assignment.mark_needs_lead(ticket_id, "assignment failed", "agent")
        except Exception:  # noqa: BLE001
            pass  # the database itself is down: nothing more to record


def _settle(ticket_id: int, result: dict, pv: str) -> None:
    """Tries Claude's pick, then the rule-based ranking, then Needs a lead. A ticket that already has an assignee stays put."""
    row = db.query("SELECT customer_email, assigned_to, category, priority FROM tickets WHERE id=?", (ticket_id,))[0]
    if row["assigned_to"] is not None:
        return
    similar = _similar_id(result.get("similar_ticket_id"), ticket_id, row["customer_email"])
    note = f"prompt=triage/{pv}"
    people = assignment.load_roster()
    pick, why = result.get("assignee"), ""
    if isinstance(pick, str) and pick.strip():
        check = assignment.validate(people, pick.strip(), row["category"])
        person = next((p for p in people if p.username == pick.strip()), None)
        if check.ok and person is not None:
            reason = redaction.redact_pii(str(result.get("reason") or "")).strip() or "Chosen by Claude."
            if assignment.assign(ticket_id, person.id, "claude", reason, "agent", similar, note=note).ok:
                return
            why = f"{pick} was taken or full by the time it was saved. "
        else:
            why = "invalid"   # the AI's pick cannot be used; the reason below is written in plain words
    facts = assignment.TicketFacts(row["category"], row["priority"], assignment.continuity_resolver(similar, row["customer_email"]))
    decision = assignment.decide(people, facts)
    for cand in decision.ranked:
        if assignment.assign(ticket_id, cand.person.id, "fallback", _rule_reason(why, row["category"], cand), "agent", similar, note=note).ok:
            return
    assignment.mark_needs_lead(ticket_id, ("" if why == "invalid" else why) + (decision.reason if not decision.ranked else f"no specialist for {row['category']} has free capacity"),
                               "agent")
