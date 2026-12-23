"""BR-27 A2: the automatic reply to a password reset request. A fixed message, not written by the AI, that points the customer
to the Forgot password page. It reads no account data and sends no email: only the customer's own request on that page does."""
from . import action_settings, config

ACTION = "password_reset"
# The words account recovery tickets use; the blocked-topic check lets these through, while "locked out" and "hacked" still go to a person.
ALLOWED_PHRASES = ("reset my password", "forgot my password", "change my password")
REPLY = ("You can reset your password yourself in a minute. On the Lumo sign-in page choose \"Forgot password?\", enter your username or "
         "email address and we send a link to the email address on your account. The link works for {minutes} minutes and can be used once. "
         "If it does not arrive, check your spam folder and try again.")


def intent(t: dict) -> bool:
    """Tells whether the AI read this ticket as a password reset request, whatever the switch says."""
    return t.get("action_intent") == ACTION


def applies(t: dict) -> bool:
    """Tells whether this ticket takes the password reset path: that intent and the lead's switch for it on."""
    return intent(t) and action_settings.is_enabled(ACTION)


def text() -> str:
    """Returns the full reply: the fixed message with the link lifetime, then the footer every automatic reply ends with."""
    return f"{REPLY.format(minutes=config.RESET_TOKEN_MINUTES)}\n\n{config.AUTO_REPLY_FOOTER}"
