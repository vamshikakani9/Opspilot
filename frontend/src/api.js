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
    throw new Error(message(body.detail, r.statusText || `Request failed (${r.status})`));
  }
  return r.json();
}

const qs = (o) => {
  const p = new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null));
  return p.toString() ? `?${p}` : "";
};

export const api = {
  health: () => req("/health"),
  tickets: (filters = {}) => req(`/tickets${qs(filters)}`),
  ticket: (id) => req(`/tickets/${id}`),
  steps: (id) => req(`/tickets/${id}/steps`),
  backlogStatus: () => req("/triage/backlog"),
  startBacklog: () => req("/triage/backlog", { method: "POST" }),
  updateTicket: (id, reviewer, fields) => req(`/tickets/${id}`, { method: "PATCH", body: { reviewer, ...fields } }),
  createTicket: (t, { defer = false } = {}) => req(`/tickets${defer ? "?defer_triage=true" : ""}`, { method: "POST", body: t }),
  autoTriage: (id) => req(`/tickets/${id}/auto-triage`, { method: "POST" }),
  addAttachment: (id, file, reviewer, allowAi) => {
    const form = new FormData();
    form.append("file", file);
    form.append("reviewer", reviewer);
    form.append("allow_ai", allowAi ? "true" : "false");
    return req(`/tickets/${id}/attachments`, { method: "POST", body: form });
  },
  deleteAttachment: (id, reviewer) => req(`/attachments/${id}?reviewer=${encodeURIComponent(reviewer)}`, { method: "DELETE" }),
  triage: (id) => req(`/tickets/${id}/triage`, { method: "POST" }),
  draft: (id) => req(`/tickets/${id}/draft`, { method: "POST" }),
  addReply: (id, reviewer, draft, source_doc_ids) => req(`/tickets/${id}/replies`, { method: "POST", body: { reviewer, draft, source_doc_ids } }),
  approve: (rid, reviewer, edited_draft) => req(`/replies/${rid}/approve`, { method: "POST", body: { reviewer, edited_draft } }),
  regenerate: (rid, reviewer) => req(`/replies/${rid}/regenerate`, { method: "POST", body: { reviewer } }),
  reject: (rid, reviewer) => req(`/replies/${rid}/reject`, { method: "POST", body: { reviewer } }),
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
  usage: (days = 30) => req(`/usage/summary?days=${days}`),
  ask: (question) => req("/analytics/ask", { method: "POST", body: { question } }),
};
