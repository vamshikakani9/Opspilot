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
  createTicket: (t) => req("/tickets", { method: "POST", body: t }),
  triage: (id) => req(`/tickets/${id}/triage`, { method: "POST" }),
  draft: (id) => req(`/tickets/${id}/draft`, { method: "POST" }),
  approve: (rid, reviewer, edited_draft) => req(`/replies/${rid}/approve`, { method: "POST", body: { reviewer, edited_draft } }),
  regenerate: (rid, reviewer) => req(`/replies/${rid}/regenerate`, { method: "POST", body: { reviewer } }),
  reject: (rid, reviewer) => req(`/replies/${rid}/reject`, { method: "POST", body: { reviewer } }),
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
