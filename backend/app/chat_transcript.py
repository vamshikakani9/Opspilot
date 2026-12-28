"""Plain-text live chat transcript for the AI's ticket context: who said what, newest messages kept, no team-only fields."""
from . import db

MAX_TRANSCRIPT = 6000
SPEAKERS = {"customer": "Customer", "ai": "AI assistant", "system": "Automatic message"}
HEAD = "The live chat before the customer asked to talk to our team (earlier messages first):"


def for_session(sid: int) -> str:
    """Writes one chat as plain text, keeping the newest messages when it is long and saying how many were left out."""
    lines = [f"{SPEAKERS[r['role']]}: " + " ".join(x for x in (r["body"], "[the customer attached a photo]" if r["photo_id"] else "") if x)
             for r in db.query("SELECT role, body, photo_id FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))]
    kept: list[str] = []
    size = len(HEAD)
    for line in reversed(lines):
        if kept and size + len(line) + 2 > MAX_TRANSCRIPT:
            break
        kept.append(line)
        size += len(line) + 2
    left_out = len(lines) - len(kept)
    return "\n\n".join([HEAD, *([f"[{left_out} earlier messages left out]"] if left_out else []), *reversed(kept)])


def for_ticket(tid: int) -> str:
    """Returns the transcript of the chat linked to a ticket, or "" when the ticket did not come from a chat."""
    rows = db.query("SELECT id FROM chat_sessions WHERE ticket_id=?", (tid,))
    return for_session(rows[0]["id"]) if rows else ""
