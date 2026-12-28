import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def _is_placeholder(key: str) -> bool:
    k = key.strip().lower()
    return not k or "..." in k or "placeholder" in k or k.startswith("your") or k == "changeme"


_raw_key = os.getenv("ANTHROPIC_API_KEY", "")
if _is_placeholder(_raw_key):
    # Treat a template value as "no key": remove it from the environment too, otherwise the SDK
    # would read the placeholder itself and send it, shadowing a signed-in `ant auth login` profile.
    os.environ.pop("ANTHROPIC_API_KEY", None)
    ANTHROPIC_API_KEY = ""
else:
    ANTHROPIC_API_KEY = _raw_key.strip()
HAS_API_KEY = bool(ANTHROPIC_API_KEY)

MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
CLAUDE_TIMEOUT_S = float(os.getenv("CLAUDE_TIMEOUT_S", "60"))
CLAUDE_MAX_RETRIES = int(os.getenv("CLAUDE_MAX_RETRIES", "2"))  # SDK retries 429/5xx/timeouts with backoff
# Triage every new ticket in the background right after it is created. Each one is a paid Claude call; set 0 to turn it off.
AUTO_TRIAGE = os.getenv("AUTO_TRIAGE", "1").strip().lower() not in ("0", "false", "no", "off", "")

# Most Claude spend OpsPilot may start by itself in one day (automatic analysis and batch only; drafting and Ask Docs
# are started by a person and are not capped). The day runs 00:00 to 24:00 UTC, which is 05:30 to 05:30 IST.
try:
    DAILY_AUTO_COST_CAP_USD = float(os.getenv("DAILY_AUTO_COST_CAP_USD", "1.00"))
except ValueError:
    DAILY_AUTO_COST_CAP_USD = 1.00

# "development" allows the DEMO ONLY user seed; anything else refuses it.
ENV = os.getenv("ENV", "").strip().lower()
# Set 1 when the app is served over https, so the session cookie is only sent encrypted.
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0").strip().lower() in ("1", "true", "yes", "on")

DB_CONN = os.environ.get(
    "DB_CONN",
    r"DRIVER={ODBC Driver 18 for SQL Server};SERVER=.\SQLEXPRESS;DATABASE=opspilot;"
    r"Trusted_Connection=yes;TrustServerCertificate=yes;",
)
MCP_SERVER_PATH = str(Path(__file__).resolve().parents[2] / "mcp_server" / "server.py")

# BR-24 auto-reply. The AI may only read a ticket as informational; these decide when that is trusted.
AUTO_REPLY_THRESHOLD = float(os.getenv("AUTO_REPLY_THRESHOLD", "0.85"))
# BR-29: a general billing or account question needs more confidence than a normal plain question (never lower than the normal one).
BILLING_INFO_THRESHOLD = max(float(os.getenv("BILLING_INFO_THRESHOLD", "0.90")), AUTO_REPLY_THRESHOLD)
# Phrases (lower case) that keep a ticket away from auto-reply: money, account changes, legal and security topics.
# Phrases, not single words like "account" or "security", so a plain how-to question is not blocked by accident.
BLOCKED_TOPIC_PHRASES = (
    "refund", "money back", "chargeback", "charged twice", "double charged", "overcharged", "unauthorised charge",
    "unauthorized charge", "cancel my subscription", "cancel my account", "delete my account", "close my account",
    "change my email", "change my password", "reset my password", "forgot my password", "locked out", "hacked",
    "data breach", "security breach", "vulnerability", "lawsuit", "legal action", "lawyer", "solicitor", "sue ", "gdpr",
    "compensation", "dispute", "fraud",
)

# Most automatic replies one customer can get in a UTC day (counts eligible, held and sent), and the longest reply allowed.
AUTO_REPLY_PER_CUSTOMER_PER_DAY = int(os.getenv("AUTO_REPLY_PER_CUSTOMER_PER_DAY", "3"))
AUTO_REPLY_MAX_CHARS = 1200
# A decision stuck in "checking" this long (the server stopped mid-decision) is closed as blocked at the next start.
AUTO_REPLY_CHECKING_STALE_MINUTES = 10
# The sentence code adds to every automatic reply (never the AI). BR-25 (email channel) will change it.
AUTO_REPLY_FOOTER = "Not quite right? Use the buttons below your reply."


def parse_hold_minutes(raw: str | None) -> int:
    """Reads the auto-reply hold in minutes: 0 (send straight away) to 60, else the default 5 (a blank, non-numeric or out-of-range value never means 0)."""
    try:
        value = int((raw or "").strip())
    except ValueError:
        return 5
    return value if 0 <= value <= 60 else 5


def parse_close_minutes(raw: str | None) -> int:
    """Reads the auto-close wait in minutes: 1 to 20160 (14 days), else the default 4320 (3 days); never 0."""
    try:
        value = int((raw or "").strip())
    except ValueError:
        return 4320
    return value if 1 <= value <= 20160 else 4320


def parse_reopen_days(raw: str | None) -> int:
    """Reads how many days after resolving a customer may still reopen: 1 to 365, else the default 7."""
    try:
        value = int((raw or "").strip())
    except ValueError:
        return 7
    return value if 1 <= value <= 365 else 7


# BR-32: a ticket whose reply was sent waits this long for the customer, then closes by itself. Demos use 1.
AUTO_CLOSE_MINUTES = parse_close_minutes(os.getenv("AUTO_CLOSE_MINUTES"))
REOPEN_DAYS = parse_reopen_days(os.getenv("REOPEN_DAYS"))
# How long an AI reply waits before it is sent, during which the assignee or the lead can Cancel or Edit it. 0 sends straight after the checks. Demos use 1.
AUTO_REPLY_HOLD_MINUTES = parse_hold_minutes(os.getenv("AUTO_REPLY_HOLD_MINUTES"))

# Shows the small grey "Answered instantly by our AI assistant" line under AI-written replies on Lumo (on unless set to 0, false, no or off).
# Reviewer agent (maker-checker): the model and time limit of the second AI that checks an auto-reply before it is sent. The on/off switch is in Settings.
REVIEWER_MODEL = os.getenv("REVIEWER_MODEL", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5"
REVIEWER_TIMEOUT_S = 10.0   # per attempt; with one retry the worst case is about 20 seconds
REVIEWER_MAX_RETRIES = 1



def parse_chat_cap(raw: str | None) -> int:
    """Reads the daily chat answer limit per customer: a whole number from 1 to 100, anything else means 10."""
    try:
        value = int((raw or "").strip())
    except ValueError:
        return 10
    return value if 1 <= value <= 100 else 10


# Live chat on Lumo: AI answers one customer may get per UTC day (separate from the ticket limit) and the longest message accepted.
LIVE_CHAT_DAILY_CAP = parse_chat_cap(os.getenv("LIVE_CHAT_DAILY_CAP"))
LIVE_CHAT_MAX_MESSAGE = 1000

# Photo damage check: customer photos live on disk, outside any web root (default <repo>/data/uploads); only the path goes in the database.
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR") or Path(__file__).resolve().parents[2] / "data" / "uploads")
PHOTO_DAILY_CAP = 3        # photo checks (AI looks at a photo) one customer may start per UTC day
PHOTO_MAX_BYTES = 5 * 1024 * 1024
PHOTO_LONG_EDGE = 1568     # photos are resized to at most this many pixels on the long side before the AI sees them

SHOW_AI_REPLY_NOTE = os.getenv("SHOW_AI_REPLY_NOTE", "1").strip().lower() not in ("0", "false", "no", "off")


def parse_signup_per_hour(raw: str | None) -> int:
    """Reads how many sign-up attempts one address may make per hour: 1 to 10000, else the default 30 (a blank, non-numeric or out-of-range value never means unlimited)."""
    try:
        value = int((raw or "").strip())
    except ValueError:
        return 30
    return value if 1 <= value <= 10000 else 30


# Sign-up attempts one client address may make per hour, successful or not. Counted in 10-minute windows (a sixth of it, rounded up), so the
# default 30 is exactly 5 per 10 minutes, as before. Raise it only for development or demos, where every test sign-up comes from 127.0.0.1.
SIGNUP_RATE_LIMIT_PER_HOUR = parse_signup_per_hour(os.getenv("SIGNUP_RATE_LIMIT_PER_HOUR"))
AUTO_REPLY_POLL_SECONDS = 15
# The background sender; the tests switch it off and call send_due() themselves.
AUTO_REPLY_POLLER = os.getenv("AUTO_REPLY_POLLER", "1").strip().lower() not in ("0", "false", "no", "off", "")


def parse_origins(raw: str | None) -> tuple[str, ...]:
    """Reads a comma separated list of origins (scheme://host:port), dropping blanks and any trailing slash."""
    return tuple(o.strip().rstrip("/") for o in (raw or "").split(",") if o.strip())


# Other sites allowed to send data-changing requests with the session cookie. The Lumo website runs on 5174; set
# WEBSITE_ORIGINS (comma separated) to change it, or to "" to allow none.
WEBSITE_ORIGINS = parse_origins(os.getenv("WEBSITE_ORIGINS", "http://localhost:5174,http://127.0.0.1:5174"))
# How long a password reset link works, in minutes.
RESET_TOKEN_MINUTES = 30
# Where links in emails to customers point (the first allowed website origin; empty when none is allowed).
WEBSITE_URL = WEBSITE_ORIGINS[0] if WEBSITE_ORIGINS else ""
