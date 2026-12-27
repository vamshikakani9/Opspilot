"""Sign-off rules for every reply a customer can receive: staff names never appear, the team signs as one.

Drafts are normalised when they are saved (a trailing staff name becomes the team name) and a reply whose closing lines still name
a staff member is refused before it is sent, whoever wrote it (a person's edit, an AI draft or an automatic reply)."""
import re

from . import db

TEAM_SIGNOFF = "Lumo Support team"
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")
_CLOSERS = re.compile(r"^(?:best|kind regards|warm regards|regards|best wishes|many thanks|thanks|thank you|cheers|sincerely|yours sincerely|take care)[,!. ]*$", re.I)
STAFF_SIGNOFF = f"The reply is signed with a staff name. Sign off as \"{TEAM_SIGNOFF}\" only."


def staff_names() -> set[str]:
    """Returns the lower-case first names and full display names of every ops user, the names a customer must never see signed on a reply."""
    names: set[str] = set()
    for r in db.query("SELECT display_name FROM users WHERE role IN ('ops_specialist', 'ops_lead')"):
        words = _WORD.findall(r["display_name"] or "")
        if words:
            names.add(words[0].lower())
            names.add(" ".join(words).lower())
    return names


def _closing(text: str) -> list[str]:
    """Returns the last three non-empty lines of a reply, stripped of dashes and punctuation, where a sign-off would be."""
    lines = [ln.strip().strip("-—–~* ").strip() for ln in text.strip().splitlines() if ln.strip()]
    return lines[-3:]


def signed_by_staff(text: str) -> bool:
    """Tells whether the closing lines of a reply are a staff first name or full name (alone, or after a valediction such as "Best,")."""
    names = staff_names()
    for line in _closing(text):
        bare = line.rstrip(",.! ").lower()
        if bare in names or any(bare.endswith(", " + n) or bare.endswith("- " + n) for n in names):
            return True
    return False


def normalise(text: str) -> str:
    """Replaces a trailing staff-name sign-off with the team sign-off, leaving everything else untouched."""
    lines = text.rstrip().split("\n")
    names = staff_names()
    for i in range(len(lines) - 1, max(len(lines) - 4, -1), -1):
        bare = lines[i].strip().strip("-—–~* ").rstrip(",.! ").lower()
        if bare in names:
            lines[i] = TEAM_SIGNOFF
            if i > 0 and not _CLOSERS.match(lines[i - 1].strip()) and lines[i - 1].strip():
                pass
            return "\n".join(lines)
    return text
