"""Team load and ticket ownership for ops users (BR-23): who may decide a draft, who may reassign, and the reassign route.

Rules live in .claude/rules/feature-assignment.md. The capacity and expertise checks are not repeated here: they happen
inside assignment.assign, in one locked transaction.
"""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import assignment, auth, db

router = APIRouter(prefix="/api")
OPS = Depends(auth.require_ops)
MIN_REASON, MAX_REASON = 3, 300


def is_lead(user: dict) -> bool:
    """Tells whether the signed-in user is the ops lead."""
    return user["role"] == "ops_lead"


def owns(user: dict, ticket: dict) -> bool:
    """Tells whether the ticket's assignee is this user; an unassigned ticket belongs to nobody."""
    return ticket["assigned_to"] is not None and ticket["assigned_to"] == user["id"]


def may_decide(user: dict, ticket: dict) -> bool:
    """Tells whether the user may approve, reject or regenerate a draft: the assignee or the ops lead (so an unassigned ticket is the lead's)."""
    return is_lead(user) or owns(user, ticket)


def may_reassign(user: dict, ticket: dict) -> bool:
    """Tells whether the user may move the ticket: the ops lead or its current assignee, never a specialist taking someone else's."""
    return is_lead(user) or owns(user, ticket)


def deny(user: dict, action: str, ticket_id: int, message: str):
    """Audits a refused attempt (actor, action and ticket) and answers 403 with the plain sentence."""
    db.audit(user["username"], "action_denied", f"ticket={ticket_id} action={action}", ticket_id=ticket_id, outcome=message)
    raise HTTPException(403, message)


def require_decide(user: dict, ticket_id: int, action: str) -> None:
    """Refuses with 403 unless the user is the ticket's assignee or the ops lead; an unknown ticket passes (callers return their own 404)."""
    rows = db.query("SELECT assigned_to FROM tickets WHERE id=?", (ticket_id,))
    if rows and not may_decide(user, rows[0]):
        deny(user, action, ticket_id, f"Only the assignee or the ops lead can {action} a draft on this ticket.")


@router.get("/team")
def team(user: dict = OPS):
    """Lists the active ops users with their open load and capacity, for the load strip and the reassign list."""
    return [{"id": p.id, "display_name": p.display_name, "username": p.username, "role": p.role, "open_count": p.open_count,
             "max_open": p.max_open, "free": p.free, "main": sorted(p.main), "also": sorted(p.also)}
            for p in assignment.load_roster() if assignment.can_work(p)]


class ReassignIn(BaseModel):
    """Who should get the ticket, why, and (lead only) whether to go over their capacity."""
    assignee_id: int
    reason: str
    allow_over_capacity: bool = False


@router.post("/tickets/{tid}/reassign")
def reassign(tid: int, body: ReassignIn, user: dict = OPS):
    """Moves a ticket to another ops user as the signed-in user: only the lead or the current assignee, with a reason.
    Capacity and expertise are checked atomically; only the lead may override capacity. A pending draft stays pending."""
    rows = db.query("SELECT id, status, assigned_to, similar_ticket_id FROM tickets WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404, "ticket not found")
    t = rows[0]
    if not may_reassign(user, t):
        deny(user, "reassign", tid, "Only the ops lead or the ticket's current assignee can reassign it.")
    if body.allow_over_capacity and not is_lead(user):
        deny(user, "over_capacity", tid, "Only the ops lead can assign someone over their capacity.")
    reason = body.reason.strip()
    if not MIN_REASON <= len(reason) <= MAX_REASON:
        raise HTTPException(422, f"Give a short reason ({MIN_REASON} to {MAX_REASON} characters).")
    if t["status"] == "resolved":
        raise HTTPException(409, "A resolved ticket cannot be reassigned.")
    if t["assigned_to"] == body.assignee_id:
        raise HTTPException(422, "The ticket is already assigned to that person.")
    result = assignment.assign(tid, body.assignee_id, "manual", reason, user["username"], similar_ticket_id=t["similar_ticket_id"],
                               allow_over_capacity=body.allow_over_capacity)
    if not result.ok:
        status = 404 if result.code == "ticket" else 409 if result.code in ("capacity", "category", "resolved") else 422
        return JSONResponse(status_code=status, content={"detail": result.reason, "code": result.code})
    return {"ticket_id": tid, "assigned_to": body.assignee_id}
