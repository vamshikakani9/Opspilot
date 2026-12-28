"""The one place for the AI Health page's targets: when a number is green, amber or red, and how much data is needed before a light is shown.

Change a number here and the page, its hover text and the tests that read this file follow; nothing else holds a threshold."""
import re

MIN_SAMPLE = 10          # fewer cases than this in a period: the light is grey ("Not enough data yet"), never red or green
PERIODS = {"today": 1, "7d": 7, "30d": 30}   # days in each period (UTC); "today" is the UTC day so far
PERIOD_LABELS = {"today": "Today (UTC)", "7d": "Last 7 days (UTC)", "30d": "Last 30 days (UTC)"}
EXAMPLES_LIMIT = 25      # rows shown when a tile is clicked

# direction: "lower" means a smaller number is better. amber/red are the edges: lower-is-better goes amber above `amber` and red above `red`;
# higher-is-better goes amber below `amber` and red below `red`. amber and red both None: an information tile with no light.
THRESHOLDS = {
    "reviewer_hold_rate": {"label": "Reviewer holds", "group": "Quality", "unit": "%", "direction": "lower", "amber": 15, "red": 25,
                           "what": "Share of AI replies the independent reviewer held back for a person."},
    "edit_rate": {"label": "Drafts edited by staff", "group": "Quality", "unit": "%", "direction": "lower", "amber": 40, "red": 60,
                  "what": "Share of AI drafts a person edited or rejected instead of approving unchanged."},
    "reopen_rate": {"label": "Reopened after an AI reply", "group": "Quality", "unit": "%", "direction": "lower", "amber": 10, "red": 20,
                    "what": "Share of sent AI replies after which the customer said they still needed help."},
    "ai_resolved_rate": {"label": "Handled without a person", "group": "Quality", "unit": "%", "direction": "higher", "amber": 20, "red": 5,
                         "what": "Share of tickets and chats the AI handled start to finish."},
    "handoff_rate": {"label": "Hand-offs to a person", "group": "Quality", "unit": "%", "direction": "lower", "amber": 50, "red": 70,
                     "what": "Share of AI attempts that ended with the AI passing the case to a person, for any reason."},
    "photo_override_rate": {"label": "Photo checks overridden", "group": "Quality", "unit": "%", "direction": "lower", "amber": 25, "red": 40,
                            "what": "Of photo assessments a person decided on, the share they overrode."},
    "latency_p95": {"label": "Response time (slowest 5%)", "group": "Efficiency", "unit": "s", "direction": "lower", "amber": 15, "red": 30,
                    "what": "95th percentile time of an AI call, across all features."},
    "cost_per_ticket": {"label": "Cost per ticket or chat", "group": "Efficiency", "unit": "$", "direction": "lower", "amber": 0.10, "red": 0.25,
                        "what": "Average AI spend on one ticket or chat (every call made for it)."},
    "cost_per_ai_resolved": {"label": "Cost per AI-handled case", "group": "Efficiency", "unit": "$", "direction": "lower", "amber": 0.08, "red": 0.20,
                             "what": "Average AI spend on a ticket or chat the AI handled without a person."},
    "spend_vs_cap": {"label": "Automatic spend vs the daily cap", "group": "Efficiency", "unit": "%", "direction": "lower", "amber": 70, "red": 90,
                     "what": "Automatic AI spend as a share of the daily cost cap, for the days in the period."},
    "error_rate": {"label": "AI call errors", "group": "Efficiency", "unit": "%", "direction": "lower", "amber": 2, "red": 5,
                   "what": "Share of AI calls that failed."},
    "retry_rate": {"label": "Triage retries", "group": "Efficiency", "unit": "%", "direction": "lower", "amber": 10, "red": 20,
                   "what": "Share of ticket analyses that needed a second try (retries inside the AI library are not visible)."},
    "cache_hit_rate": {"label": "Prompt cache hits", "group": "Efficiency", "unit": "%", "direction": "higher", "amber": None, "red": None,
                       "what": "Share of input tokens served from the prompt cache (cheaper and faster). No target: it shows the effect of caching."},
    "guardrails": {"label": "Guardrail triggers", "group": "Safety", "unit": "", "direction": "lower", "amber": None, "red": None,
                   "what": "Times a safety check stopped something: suspected injection, blocked wording, vendor name, reviewer holds."},
}

# Why the reviewer held a reply, grouped by what its reason says. First match wins; anything else is "Other" (always shown).
HOLD_GROUPS = (
    ("Reviewer could not check", re.compile(r"could not be read|could not check|incomplete|unknown verdict|timed? ?out|unavailable|\berror\b", re.I)),
    ("Does not answer the question", re.compile(r"does not answer|doesn'?t answer|not answer|unrelated|off.?topic|next steps?|(?:what|how) (?:the customer |they |to )?(?:should|can|could|needs? to|to) (?:do|proceed)|should do next|do next|"
                                                 r"(?:never|does not|doesn'?t|fails? to) (?:says?|tells?|explains?|mentions?|states?|gives?)|leaves? the customer|ignores", re.I)),
    ("Promise, offer or money", re.compile(r"refund|promis|guarantee|credit|\boffer|exception|replacement|compensat|money|commit|delivery date|date promise|specific date", re.I)),
    ("Internal information", re.compile(r"internal|confidence|priority|staff|assignee|analysis|prompt|how it was", re.I)),
    ("Customer upset or wants a person", re.compile(r"upset|angry|anger|frustrat|distress|complain|manager|legal|wants? (?:a|to speak)|person", re.I)),
    ("A fact is not in the sources", re.compile(r"not (?:in|found in|supported|stated|mentioned)|invented|unsupported|not supported|source|made up|not (?:given|provided)|hours", re.I)),
    ("Tone or sign-off", re.compile(r"tone|polite|brand|signed|signature|sign-?off|rude|choppy|repetitive|repetition|robotic|awkward|natural|stilted|stiff|clunky|curt|abrupt|grammar", re.I)),
)
# Phrases saying a reply does NOT promise or offer something; cut out before grouping so "promises nothing" is not read as a promise.
NEGATED = re.compile(r"(?:\b(?:no|nothing|without|never|not|n't)\W+(?:\w+\W+){0,2}?(?:promis\w*|offer\w*|refund\w*|guarantee\w*|commit\w*|credit\w*|compensat\w*|exception\w*)(?:\W+(?:an?|any|the)\W+\w+)?)|"
                     r"(?:(?:promis|offer|guarantee|commit|refund)\w*\s+(?:nothing|no\b|nobody|neither))|(?:nothing\s+(?:is\s+)?(?:promised|offered|guaranteed|committed))", re.I)
# Why the AI handed a case to a person, grouped from the stored reason text. First match wins.
HANDOFF_GROUPS = (
    ("AI auto-reply switched off", re.compile(r"switched off|is off|disabled", re.I)),
    ("Daily limit or cost cap", re.compile(r"daily_cap|cost_cap|daily limit|cost cap|limit of", re.I)),
    ("No matching document", re.compile(r"did not hold the answer|no matching|no document|not found", re.I)),
    ("Photo not usable", re.compile(r"photo not usable|not usable|poor|not glasses", re.I)),
    ("Held by the reviewer", re.compile(r"held by the reviewer|reviewer", re.I)),
    ("Blocked wording or vendor name", re.compile(r"the reply (?:contains|names)|names the ai vendor", re.I)),
    ("AI error or unusable answer", re.compile(r"could not|did not return|unusable|failed|error", re.I)),
    ("Low confidence or not eligible", re.compile(r"confidence|eligible|category|sentiment|english|intent|injection|negative|not sent automatically|check", re.I)),
)
