"""Picks and records who handles a ticket: hard rules, scoring, fallback choice and an atomic assign.

Source of truth for every rule and number here: docs/assignment-scoring.md (the brief, the few-shot examples in
backend/prompts/assign_examples/v1.md and the eval cases must agree with it). No Claude calls and no routes live here.
"""
from dataclasses import dataclass, field

from security import redaction

from . import db

CATEGORIES = ("billing", "account", "shipping", "technical", "other")
OPS_ROLES = ("ops_specialist", "ops_lead")
SOURCES = ("claude", "fallback", "manual", "needs_lead")

POINTS_MAIN = 3.0
POINTS_ALSO = 1.0
POINTS_CONTINUITY = 2.0
POINTS_PER_FREE_SLOT = 0.25
POINTS_URGENT_LEAD = 2.0
POINTS_LOW_PRIORITY_BUSY = -1.0
BUSY_NUMERATOR, BUSY_DENOMINATOR = 3, 4  # "busy" means 75% of capacity or more


@dataclass(frozen=True)
class Person:
    """An ops user with the expertise, capacity and current load the rules need."""
    id: int
    username: str
    role: str
    main: frozenset
    also: frozenset
    max_open: int
    open_count: int
    active: bool = True
    display_name: str = ""

    @property
    def free(self) -> int:
        """Counts the open slots left; never below zero."""
        return max(self.max_open - self.open_count, 0)


@dataclass(frozen=True)
class TicketFacts:
    """What scoring needs to know about a ticket; resolver_id is who resolved the similar earlier ticket, if anyone."""
    category: str
    priority: str | None = None
    resolver_id: int | None = None


@dataclass
class Candidate:
    """An eligible person with their score and the list of (reason, points) that make it up."""
    person: Person
    points: float
    breakdown: list = field(default_factory=list)

    def explain(self) -> str:
        """Writes the score as a short sum, for audit rows and reasons."""
        parts = " ".join(f"{p:+g} {label}" for label, p in self.breakdown)
        return f"{self.person.username}: {parts} = {self.points:g}"


@dataclass
class Decision:
    """The rule-based answer: the winner (None means Needs a lead), the full ranking and a reason."""
    assignee: Person | None
    ranked: list
    reason: str


@dataclass
class Result:
    """The outcome of an assign call: ok, plus the reason and a short machine code (capacity, expertise, ...) when refused."""
    ok: bool
    reason: str = ""
    code: str = ""


def covers(person: Person, category: str) -> bool:
    """Tells whether the category is the person's main expertise or in their also-handles list; every specialist covers "other"."""
    return category in person.main or category in person.also or (category == "other" and person.role == "ops_specialist")


def can_work(person: Person) -> bool:
    """Tells whether the person is an active ops user; customers and inactive accounts never qualify."""
    return person.active and person.role in OPS_ROLES


def eligible(people: list, category: str) -> list:
    """Returns the people who pass the hard rules: active ops user, covers the category, has a free slot.
    An "other" ticket goes to a specialist; the lead is considered only when no specialist has a free slot."""
    pool = [p for p in people if can_work(p) and covers(p, category) and p.free > 0]
    if category == "other" and any(p.role == "ops_specialist" for p in pool):
        pool = [p for p in pool if p.role == "ops_specialist"]
    return pool


def expert_available(people: list, category: str) -> bool:
    """Tells whether any active specialist with this category as main expertise has a free slot.
    Decides the lead's urgent bonus; a category nobody mains (other) is never available."""
    return any(p.role == "ops_specialist" and can_work(p) and category in p.main and p.free > 0 for p in people)


def score(person: Person, ticket: TicketFacts, people: list) -> Candidate:
    """Scores one person with the table in docs/assignment-scoring.md and keeps each factor for the explanation."""
    parts = []
    if ticket.category in person.main:
        parts.append(("main expertise", POINTS_MAIN))
    elif ticket.category in person.also:
        parts.append(("also handles", POINTS_ALSO))
    if ticket.resolver_id is not None and person.id == ticket.resolver_id:
        parts.append(("resolved the earlier ticket", POINTS_CONTINUITY))
    if person.free:
        parts.append((f"{person.free} free slots", person.free * POINTS_PER_FREE_SLOT))
    # the lead only takes urgent work when no main-expert specialist could (otherwise an available expert would lose on points)
    if ticket.priority == "urgent" and person.role == "ops_lead" and not expert_available(people, ticket.category):
        parts.append(("urgent and no expert free", POINTS_URGENT_LEAD))
    if ticket.priority == "low" and person.open_count * BUSY_DENOMINATOR >= person.max_open * BUSY_NUMERATOR:
        parts.append(("low priority and busy", POINTS_LOW_PRIORITY_BUSY))
    return Candidate(person, sum(p for _, p in parts), parts)


def rank(people: list, ticket: TicketFacts) -> list:
    """Scores everyone who passes the hard rules, best first; ties go to fewer open tickets, then username."""
    scored = [score(p, ticket, people) for p in eligible(people, ticket.category)]
    return sorted(scored, key=lambda c: (-c.points, c.person.open_count, c.person.username))


def decide(people: list, ticket: TicketFacts) -> Decision:
    """Picks the top-scoring eligible person, or explains why nobody can take the ticket (Needs a lead)."""
    ranked = rank(people, ticket)
    if ranked:
        best = ranked[0]
        return Decision(best.person, ranked, f"Rule-based choice: {best.explain()}")
    if not any(can_work(p) and covers(p, ticket.category) for p in people):
        return Decision(None, [], f"no active ops user covers {ticket.category}")
    return Decision(None, [], f"no specialist for {ticket.category} has free capacity")


def validate(people: list, username: str, category: str) -> Result:
    """Accepts or rejects a proposed assignee against the hard rules, with a plain reason."""
    person = next((p for p in people if p.username == username), None)
    if person is None or person.role not in OPS_ROLES:
        return Result(False, f"{username} is not an ops user")
    if not can_work(person):
        return Result(False, f"{username} is not active")
    if not covers(person, category):
        return Result(False, f"{username} does not cover {category}")
    if person.free <= 0:
        return Result(False, f"{username} is at capacity ({person.open_count}/{person.max_open})")
    if category == "other" and person.role == "ops_lead" and any(p.role == "ops_specialist" for p in eligible(people, category)):
        return Result(False, "other tickets go to a specialist while one has a free slot")
    return Result(True)


def roster_text(people: list) -> str:
    """Describes the team for Claude: who can be chosen now (active, a free slot) and who is at capacity.
    Inactive people are left out. The format matches the few-shot examples in assign_examples."""
    def expertise(p, with_also):
        """Writes one person's expertise as text; 'every category' when they cover all five."""
        main = ", ".join(sorted(p.main)) or "none"
        every = set(CATEGORIES) <= set(p.main | p.also)
        also = "every category" if every else ", ".join(sorted(p.also))
        return f"(main: {main}; also: {also})" if with_also and also else f"(main: {main})"
    working = [p for p in people if can_work(p)]
    free = [f"{p.username} {expertise(p, True)} {p.open_count}/{p.max_open} open" for p in working if p.free > 0]
    full = [f"{p.username} {expertise(p, False)} {p.open_count}/{p.max_open}" for p in working if p.free <= 0]
    lines = ["Available now: " + ("; ".join(free) + "." if free else "nobody.")]
    if full:
        lines.append("At capacity, not selectable: " + "; ".join(full) + ".")
    return "\n".join(lines)


def load_roster() -> list:
    """Reads every ops user with their expertise, capacity and open-ticket count (status not resolved or waiting on the customer, drafts included)."""
    rows = db.query(
        "SELECT u.id, u.username, u.display_name, u.role, p.max_open, CAST(u.is_active & p.active AS BIT) AS active, "
        "(SELECT COUNT(*) FROM tickets t WHERE t.assigned_to = u.id AND t.status NOT IN ('resolved', 'waiting_customer')) AS open_count "
        "FROM users u JOIN ops_profiles p ON p.user_id = u.id WHERE u.role IN ('ops_specialist', 'ops_lead') ORDER BY u.id")
    levels: dict = {}
    for r in db.query("SELECT user_id, category, level FROM ops_expertise"):
        levels.setdefault(r["user_id"], {"main": set(), "also": set()})[r["level"]].add(r["category"])
    return [Person(r["id"], r["username"], r["role"], frozenset(levels.get(r["id"], {}).get("main", ())),
                   frozenset(levels.get(r["id"], {}).get("also", ())), r["max_open"], r["open_count"], bool(r["active"]), r["display_name"])
            for r in rows]


def continuity_resolver(similar_ticket_id: int | None, customer_email: str) -> int | None:
    """Returns who resolved the similar earlier ticket, only if it is resolved, assigned and the same customer's.
    Claude's hint is a guess: a ticket of another customer must never influence a score."""
    if similar_ticket_id is None:
        return None
    rows = db.query("SELECT assigned_to FROM tickets WHERE id=? AND status='resolved' AND assigned_to IS NOT NULL "
                    "AND LOWER(customer_email)=LOWER(?)", (similar_ticket_id, customer_email))
    return rows[0]["assigned_to"] if rows else None


def assign(ticket_id: int, user_id: int, source: str, reason: str, actor: str, similar_ticket_id: int | None = None,
           allow_over_capacity: bool = False, note: str = "") -> Result:
    """Assigns a ticket in one transaction that locks the person's profile, so two calls cannot take the last slot.
    A refusal changes nothing; over-capacity is allowed only for source manual. `note` (e.g. the prompt version) goes in the audit detail."""
    if source not in SOURCES or source == "needs_lead":
        return Result(False, f"unknown assignment source {source!r}")
    c = db.conn()
    try:
        cur = c.cursor()
        prof = cur.execute("SELECT p.max_open, p.active, u.is_active, u.role, u.username, u.display_name FROM dbo.ops_profiles p WITH (UPDLOCK, HOLDLOCK) "
                           "JOIN dbo.users u ON u.id = p.user_id WHERE p.user_id = ?", (user_id,)).fetchone()
        if prof is None or prof.role not in OPS_ROLES:
            return _refuse(c, "not an ops user", "target")
        if not (prof.active and prof.is_active):
            return _refuse(c, f"{prof.username} is not active", "inactive")
        t = cur.execute("SELECT category, status, assigned_to, DATEDIFF(SECOND, created_at, SYSUTCDATETIME()) AS age FROM dbo.tickets "
                        "WITH (UPDLOCK) WHERE id = ?", (ticket_id,)).fetchone()
        if t is None:
            return _refuse(c, "ticket not found", "ticket")
        if t.status == "resolved":
            return _refuse(c, "a resolved ticket is not assigned", "resolved")
        if not t.category:
            return _refuse(c, "the ticket has no category yet", "category")
        if not (t.category == "other" and prof.role == "ops_specialist") and not cur.execute(
                "SELECT 1 FROM dbo.ops_expertise WHERE user_id = ? AND category = ?", (user_id, t.category)).fetchone():
            return _refuse(c, f"{prof.username} does not cover {t.category}", "expertise")
        opened = cur.execute("SELECT COUNT(*) FROM dbo.tickets WHERE assigned_to = ? AND status NOT IN ('resolved', 'waiting_customer') AND id <> ?",
                             (user_id, ticket_id)).fetchone()[0]
        over = opened >= prof.max_open
        if over and not (allow_over_capacity and source == "manual"):
            return _refuse(c, f"{prof.username} is at capacity ({opened}/{prof.max_open})", "capacity")
        cur.execute("UPDATE dbo.tickets SET assigned_to = ?, assignment_reason = ?, assignment_source = ?, similar_ticket_id = ?, "
                    "assigned_at = SYSUTCDATETIME() WHERE id = ?", (user_id, reason[:500], source, similar_ticket_id, ticket_id))
        detail = f"ticket={ticket_id} assignee={prof.username} source={source} previous={t.assigned_to or 'none'} reason={reason}"
        if note:
            detail += f" {note}"
        outcome = f"{prof.display_name}{'' if source == 'fallback' else ' (' + ('AI' if source == 'claude' else source) + ')'}: {reason}"
        if over:
            outcome += f" · over capacity {opened + 1}/{prof.max_open}"
        outcome += f" · {t.age}s after the ticket was created"
        cur.execute("INSERT dbo.audit_log (actor, action, detail, ticket_id, outcome) VALUES (?,?,?,?,?)",
                    (actor, "ticket_assigned", redaction.redact(detail), ticket_id, redaction.scrub(outcome, 400)))
        c.commit()
        return Result(True)
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def _refuse(c, reason: str, code: str = "") -> Result:
    """Rolls back the open transaction (releasing its locks) and returns the refusal with its code."""
    c.rollback()
    return Result(False, reason, code)


def mark_needs_lead(ticket_id: int, reason: str, actor: str) -> bool:
    """Leaves a ticket unassigned with source needs_lead and a reason, and audits it; False if the ticket does not exist.
    Needs a lead is not a status: the lead finds these by assigned_to being empty."""
    if not db.query("SELECT 1 AS x FROM tickets WHERE id=?", (ticket_id,)):
        return False
    db.execute("UPDATE tickets SET assigned_to = NULL, assignment_reason = ?, assignment_source = 'needs_lead', assigned_at = NULL WHERE id = ?",
               (reason[:500], ticket_id))
    db.audit(actor, "needs_lead", f"ticket={ticket_id} reason={reason}", ticket_id=ticket_id, outcome=redaction.scrub(reason, 400))
    return True
