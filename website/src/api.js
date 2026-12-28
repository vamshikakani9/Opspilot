// All calls to the Lumo support API. Same-origin paths: the Vite proxy forwards /api to the backend, so cookies stay first-party.

/** An error from the API with its HTTP status and a message that is safe to show a customer. */
export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// Turns FastAPI's error body (a string, or a list of validation errors) into one plain sentence.
function messageFrom(body, status) {
  const d = body && body.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) return String(d[0].msg || "Please check what you entered.").replace(/^Value error, /, "");
  return status >= 500 ? "Something went wrong on our side. Please try again." : "That didn't work. Please try again.";
}

/** Calls the API and returns the JSON body, or throws ApiError. A network failure becomes an ApiError with status 0. */
async function call(path, { method = "GET", json, form } = {}) {
  const init = { method, credentials: "same-origin", headers: {} };
  if (json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(json);
  } else if (form) {
    init.body = form;
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError(0, "We couldn't reach Lumo support. Check your connection and try again.");
  }
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) throw new ApiError(res.status, messageFrom(body, res.status));
  return body;
}

export const api = {
  me: () => call("/api/auth/me"),
  login: (username, password) => call("/api/auth/login", { method: "POST", json: { username, password } }),
  logout: () => call("/api/auth/logout", { method: "POST" }),
  forgotPassword: (identifier) => call("/api/auth/forgot-password", { method: "POST", json: { identifier } }),
  resetPassword: (token, password) => call("/api/auth/reset-password", { method: "POST", json: { token, password } }),
  signup: (fields) => call("/api/portal/signup", { method: "POST", json: fields }),
  tickets: () => call("/api/portal/tickets"),
  ticket: (id) => call(`/api/portal/tickets/${id}`),
  createTicket: ({ subject, body, category, photo, photoAllowAi }) => {
    const form = new FormData();
    form.append("subject", subject);
    form.append("body", body);
    if (category) form.append("category", category);
    if (photo) {
      form.append("photo", photo);
      form.append("photo_allow_ai", photoAllowAi ? "true" : "false");
    }
    return call("/api/portal/tickets", { method: "POST", form });
  },
  orders: () => call("/api/portal/orders"),
  account: () => call("/api/portal/account"),
  changePlan: (choice) => call("/api/portal/plan/change", { method: "POST", json: { choice } }),
  confirmAction: (id, choice) => call(`/api/portal/actions/${id}/confirm`, { method: "POST", json: { choice } }),
  declineAction: (id) => call(`/api/portal/actions/${id}/decline`, { method: "POST" }),
  undoAction: (id) => call(`/api/portal/actions/${id}/undo`, { method: "POST" }),
  changeAddress: (order, body) => call(`/api/portal/orders/${order}/address`, { method: "POST", json: body }),
  confirmAddress: (id, body) => call(`/api/portal/address-actions/${id}/confirm`, { method: "POST", json: body }),
  declineAddress: (id) => call(`/api/portal/address-actions/${id}/decline`, { method: "POST" }),
  undoAddress: (id) => call(`/api/portal/address-actions/${id}/undo`, { method: "POST" }),
  sendInvoice: (number) => call(`/api/portal/invoices/${number}/send`, { method: "POST" }),
  confirmInvoice: (id) => call(`/api/portal/invoice-actions/${id}/confirm`, { method: "POST" }),
  declineInvoice: (id) => call(`/api/portal/invoice-actions/${id}/decline`, { method: "POST" }),
  confirm: (id) => call(`/api/portal/tickets/${id}/confirm`, { method: "POST" }),
  chatConfig: () => call("/api/portal/chat/config"),
  chatSession: () => call("/api/portal/chat/session"),
  chatSend: (message, sessionId) => call("/api/portal/chat/messages", { method: "POST", json: { message, ...(sessionId ? { session_id: sessionId } : {}) } }),
  chatPhoto: (file, message, sessionId, allowAi) => {
    const form = new FormData();
    form.append("file", file);
    form.append("message", message || "");
    if (sessionId) form.append("session_id", String(sessionId));
    form.append("allow_ai", allowAi ? "true" : "false");
    return call("/api/portal/chat/photo", { method: "POST", form });
  },
  chatHandoff: (sessionId) => call(`/api/portal/chat/sessions/${sessionId}/handoff`, { method: "POST" }),
  reopen: (id, note) => call(`/api/portal/tickets/${id}/reopen`, { method: "POST", json: { note: note || "" } }),
};
