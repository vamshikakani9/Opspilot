// Plain-words helpers for the Usage page: feature names, colours, number formats and friendly error lines.

const NAMES = {
  auto_triage: "Ticket analysis", auto_draft: "Draft replies", auto_reply: "Instant answers", reviewer: "Reviewer check",
  analytics: "Analytics questions", ask_docs: "Ask Docs", draft: "Drafts (manual)", triage: "Analysis (manual)",
};

// One colour per feature, the same in every chart (the app's purple family plus a few neighbours).
const COLOURS = {
  "Ticket analysis": "#5b3df5", "Draft replies": "#8b5cf6", "Instant answers": "#c084fc", "Reviewer check": "#2e1a8f",
  "Analytics questions": "#a21caf", "Ask Docs": "#6366f1", "Drafts (manual)": "#d8b4fe", "Analysis (manual)": "#9333ea",
};
const SPARE = ["#7c6cf0", "#4c1d95", "#e879f9", "#818cf8"];
export const OTHER = "Other";
export const OTHER_COLOUR = "#9ca3af";

/** Turns a feature key into its plain name; an unknown key is title-cased ("my_feature" becomes "My Feature"). */
export function featureName(key) {
  if (NAMES[key]) return NAMES[key];
  return String(key || "Unknown").replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Returns the colour of a feature name, stable for the same name (unknown names pick a spare colour by their letters). */
export function featureColour(name) {
  if (name === OTHER) return OTHER_COLOUR;
  if (COLOURS[name]) return COLOURS[name];
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % SPARE.length;
  return SPARE[h];
}

/** Formats money with a $ and 2 decimals (3 decimals under $0.10). */
export function money(v) {
  const n = Number(v) || 0;
  return `$${n.toFixed(n < 0.1 ? 3 : 2)}`;
}

/** Formats a large number compactly (528k, 1.2M); small numbers are shown whole. */
export function compact(v) {
  const n = Number(v) || 0;
  if (n >= 1e6) return `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace(/\.0$/, "")}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(n >= 1e5 ? 0 : 1).replace(/\.0$/, "")}k`;
  return String(Math.round(n));
}

/** Formats milliseconds as seconds with one decimal ("2.5 s"). */
export function seconds(ms) {
  return `${((Number(ms) || 0) / 1000).toFixed(1)} s`;
}

/** Gives a short friendly line for a raw error message; the raw text is kept for a tooltip. */
export function friendlyError(raw) {
  const e = String(raw || "");
  if (/authentication|api key|api_key|401|invalid x-api-key/i.test(e)) return "API key not accepted";
  if (/rate.?limit|429/i.test(e)) return "The AI service was busy (too many requests)";
  if (/timeout|timed out/i.test(e)) return "The AI took too long to answer";
  if (/overload|529|50\d|unavailable|connection/i.test(e)) return "The AI service was temporarily unavailable";
  if (/budget|limit reached|cost/i.test(e)) return "Stopped by the daily cost limit";
  return "The AI request failed";
}

/** Reads a database timestamp as UTC and tells whether it falls within the last `days` days. */
export function inRange(createdAt, days, now = Date.now()) {
  const t = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(String(createdAt)) ? createdAt : `${String(createdAt).replace(" ", "T")}Z`);
  return Number.isFinite(t) && t >= now - days * 86400000;
}

export const RANGES = [[1, "Today"], [7, "Last 7 days"], [30, "Last 30 days"], [90, "Last 90 days"]];
