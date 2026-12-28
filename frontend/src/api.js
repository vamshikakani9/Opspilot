let onUnauthorized = () => {};

/** Registers what to do when the server says the session is over (a 401 on any call except signing in). */
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

function message(detail, fallback) {
  if (Array.isArray(detail)) return detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
  return typeof detail === "string" ? detail : fallback;
}

async function req(path, opts = {}) {
  let r;
  try {
    // FormData bodies (file uploads) must not get a JSON content type: the browser adds the multipart boundary.
    const isForm = typeof FormData !== "undefined" && opts.body instanceof FormData;
    r = await fetch(`/api${path}`, {
      headers: isForm ? {} : { "Content-Type": "application/json" },
      ...opts,
      body: isForm ? opts.body : opts.body ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new Error("Cannot reach the backend. Is it running on port 8000?");
  }
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    if (r.status === 401 && path !== "/auth/login" && path !== "/auth/me") onUnauthorized();
    const err = new Error(message(body.detail, r.statusText || `Request failed (${r.status})`));
    err.status = r.status;
    if (body.code) err.code = body.code;   // a refused reassign says why (for example capacity)
    if (body.resets_at) err.resetsAt = body.resets_at;   // a 429 from the daily ticket limit says when it resets (UTC)
    throw err;
  }
  return r.json();
}

const qs = (o) => {
  const p = new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null));
  return p.toString() ? `?${p}` : "";
};

export const api = {
  health: () => req("/health"),
  me: () => req("/auth/me"),
  login: (username, password, keepSignedIn) => req("/auth/login", { method: "POST", body: { username, password, keep_signed_in: keepSignedIn } }),
  logout: () => req("/auth/logout", { method: "POST" }),
  tickets: (filters = {}) => req(`/tickets${qs(filters)}`),
  ticket: (id) => req(`/tickets/${id}`),
  steps: (id) => req(`/tickets/${id}/steps`),
  backlogStatus: () => req("/triage/backlog"),
  startBacklog: () => req("/triage/backlog", { method: "POST" }),
  updateTicket: (id, fields) => req(`/tickets/${id}`, { method: "PATCH", body: fields }),
  customers: () => req("/customers"),
  team: () => req("/team"),
  reassign: (id, body) => req(`/tickets/${id}/reassign`, { method: "POST", body }),
  portalTickets: () => req("/portal/tickets"),
  portalTicket: (id) => req(`/portal/tickets/${id}`),
  portalLimit: () => req("/portal/limit"),
  portalCreate: (form) => req("/portal/tickets", { method: "POST", body: form }),
  createTicket: (t, { defer = false } = {}) => req(`/tickets${defer ? "?defer_triage=true" : ""}`, { method: "POST", body: t }),
  autoTriage: (id) => req(`/tickets/${id}/auto-triage`, { method: "POST" }),
  addAttachment: (id, file, allowAi) => {
    const form = new FormData();
    form.append("file", file);
    form.append("allow_ai", allowAi ? "true" : "false");
    return req(`/tickets/${id}/attachments`, { method: "POST", body: form });
  },
  deleteAttachment: (id) => req(`/attachments/${id}`, { method: "DELETE" }),
  confirmPhoto: (id, note) => req(`/photo-assessments/${id}/confirm`, { method: "POST", body: { note } }),
  overridePhoto: (id, note) => req(`/photo-assessments/${id}/override`, { method: "POST", body: { note } }),
  triage: (id) => req(`/tickets/${id}/triage`, { method: "POST" }),
  draft: (id) => req(`/tickets/${id}/draft`, { method: "POST" }),
  addReply: (id, draft, source_doc_ids) => req(`/tickets/${id}/replies`, { method: "POST", body: { draft, source_doc_ids } }),
  approve: (rid, edited_draft) => req(`/replies/${rid}/approve`, { method: "POST", body: { edited_draft } }),
  regenerate: (rid) => req(`/replies/${rid}/regenerate`, { method: "POST", body: {} }),
  reject: (rid) => req(`/replies/${rid}/reject`, { method: "POST", body: {} }),
  /** Streams an Ask Docs answer: calls onEvent for every server-sent event and resolves when the stream ends.
   *  A refused request (validation, 5xx) rejects with the server's reason; failures mid-stream arrive as an "error" event. */
  askDocs: async (question, { onEvent, signal } = {}) => {
    let r;
    try {
      r = await fetch("/api/ask-docs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }), signal });
    } catch (e) {
      if (e.name === "AbortError") throw e;
      throw new Error("Cannot reach the backend. Is it running on port 8000?");
    }
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      if (r.status === 401) onUnauthorized();
      throw new Error(message(body.detail, r.statusText || `Request failed (${r.status})`));
    }
    // Parses one event block (its "data:" line) and passes it to onEvent.
    const emit = (block) => {
      const line = block.split("\n").find((l) => l.startsWith("data: "));
      if (!line) return;
      try { onEvent?.(JSON.parse(line.slice(6))); } catch { /* a malformed event is skipped */ }
    };
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let end;
      while ((end = buffer.indexOf("\n\n")) >= 0) {   // an event may arrive split across chunks, so only whole ones are parsed
        emit(buffer.slice(0, end));
        buffer = buffer.slice(end + 2);
      }
    }
    if (buffer.trim()) emit(buffer);
  },
  autoReplySettings: () => req("/settings/auto-reply"),
  autoDraftSettings: () => req("/settings/auto-draft"),
  reopenFollowupSettings: () => req("/settings/reopen-followup"),
  setReopenFollowup: (enabled) => req("/settings/reopen-followup", { method: "PUT", body: { enabled } }),
  billingInfoSettings: () => req("/settings/billing-info"),
  setBillingInfo: (enabled) => req("/settings/billing-info", { method: "PUT", body: { enabled } }),
  reviewerSettings: () => req("/settings/reviewer"),
  setReviewer: (enabled) => req("/settings/reviewer", { method: "PUT", body: { enabled } }),
  liveChatSettings: () => req("/settings/live-chat"),
  setLiveChat: (enabled) => req("/settings/live-chat", { method: "PUT", body: { enabled } }),
  setAutoDraft: (enabled) => req("/settings/auto-draft", { method: "PUT", body: { enabled } }),
  setAutoReply: (enabled) => req("/settings/auto-reply", { method: "PUT", body: { enabled } }),
  cancelAutoReply: (rid) => req(`/auto-replies/${rid}/cancel`, { method: "POST", body: {} }),
  editAutoReply: (rid, text) => req(`/auto-replies/${rid}/edit`, { method: "POST", body: { text } }),
  documents: () => req("/documents"),
  createDocument: (d) => req("/documents", { method: "POST", body: d }),
  uploadDocument: (file, title = "") => {
    const form = new FormData();
    form.append("file", file);
    if (title.trim()) form.append("title", title.trim());
    return req("/documents/upload", { method: "POST", body: form });
  },
  deleteDocument: (id) => req(`/documents/${id}`, { method: "DELETE" }),
  audit: (filters = {}) => req(`/audit${qs(filters)}`),
  outbox: () => req("/outbox"),
  outboxNotices: () => req("/outbox/notices"),
  actionSettings: () => req("/settings/actions"),
  setActionSwitch: (action, enabled) => req(`/settings/actions/${action}`, { method: "PUT", body: { enabled } }),
  usage: (days = 30) => req(`/usage/summary?days=${days}`),
  analyticsOverview: () => req("/analytics/overview"),
  aiHealth: (period = "7d") => req(`/ai-health?period=${encodeURIComponent(period)}`),
  aiHealthExamples: (metric, period = "7d") => req(`/ai-health/examples?metric=${encodeURIComponent(metric)}&period=${encodeURIComponent(period)}`),
  ask: (question) => req("/analytics/ask", { method: "POST", body: { question } }),
};
