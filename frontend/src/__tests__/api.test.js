import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, setUnauthorizedHandler } from "../api.js";

const ok = (data) => ({ ok: true, status: 200, json: async () => data });
const fail = (status, body, statusText = "") => ({ ok: false, status, statusText, json: async () => body });

beforeEach(() => {
  globalThis.fetch = vi.fn();
});

describe("api client", () => {
  it("returns parsed JSON on success", async () => {
    fetch.mockResolvedValue(ok([{ id: 1 }]));
    expect(await api.tickets()).toEqual([{ id: 1 }]);
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets");
  });

  it("builds a query string and drops empty filters", async () => {
    fetch.mockResolvedValue(ok([]));
    await api.tickets({ status: "new", q: "", other: null });
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets?status=new");
    await api.audit({ action: "reply_", limit: 50 });
    expect(fetch.mock.calls[1][0]).toBe("/api/audit?action=reply_&limit=50");
  });

  it("encodes special characters in filters", async () => {
    fetch.mockResolvedValue(ok([]));
    await api.tickets({ q: "a&b c" });
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets?q=a%26b+c");
  });

  it("sends JSON bodies with the right method", async () => {
    fetch.mockResolvedValue(ok({ id: 9 }));
    await api.createTicket({ customer_email: "a@b.co", subject: "s", body: "b" });
    const [url, opts] = fetch.mock.calls[0];
    expect(url).toBe("/api/tickets");
    expect(opts.method).toBe("POST");
    expect(JSON.parse(opts.body)).toEqual({ customer_email: "a@b.co", subject: "s", body: "b" });
    expect(opts.headers["Content-Type"]).toBe("application/json");
  });

  it("updateTicket patches only the given fields", async () => {
    fetch.mockResolvedValue(ok({ id: 7 }));
    await api.updateTicket(7, { priority: "high" });
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets/7");
    expect(fetch.mock.calls[0][1].method).toBe("PATCH");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ priority: "high" });
  });

  describe("askDocs", () => {
    // A fetch response whose body delivers the given text pieces as separate chunks.
    const streamOf = (...pieces) => ({
      ok: true,
      body: new ReadableStream({
        start(c) { const enc = new TextEncoder(); pieces.forEach((p) => c.enqueue(enc.encode(p))); c.close(); },
      }),
    });
    const ev = (o) => `data: ${JSON.stringify(o)}\n\n`;

    it("posts the question and passes each event to the callback in order", async () => {
      // Whole events in separate chunks arrive one by one.
      fetch.mockResolvedValue(streamOf(ev({ type: "documents", documents: [] }), ev({ type: "text", text: "Hi" }), ev({ type: "done", answer: "Hi" })));
      const seen = [];
      await api.askDocs("Q?", { onEvent: (e) => seen.push(e.type) });
      expect(seen).toEqual(["documents", "text", "done"]);
      expect(fetch.mock.calls[0][0]).toBe("/api/ask-docs");
      expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ question: "Q?" });
    });

    it("rebuilds an event that arrives split across chunks", async () => {
      // A chunk boundary in the middle of an event, even inside a multi-byte character, loses nothing.
      const whole = ev({ type: "text", text: "caf\u00e9 [1]" });
      fetch.mockResolvedValue(streamOf(whole.slice(0, 10), whole.slice(10, 22), whole.slice(22) + ev({ type: "done" })));
      const seen = [];
      await api.askDocs("Q", { onEvent: (e) => seen.push(e) });
      expect(seen).toEqual([{ type: "text", text: "caf\u00e9 [1]" }, { type: "done" }]);
    });

    it("handles several events in one chunk and a last event without the closing blank line", async () => {
      // Events are separated by blank lines, and the stream may end right after the final one.
      fetch.mockResolvedValue(streamOf(ev({ type: "a" }) + ev({ type: "b" }) + 'data: {"type":"c"}'));
      const seen = [];
      await api.askDocs("Q", { onEvent: (e) => seen.push(e.type) });
      expect(seen).toEqual(["a", "b", "c"]);
    });

    it("skips a malformed event and carries on", async () => {
      // One bad line must not break the rest of the answer.
      fetch.mockResolvedValue(streamOf("data: {not json}\n\n", ev({ type: "ok" })));
      const seen = [];
      await api.askDocs("Q", { onEvent: (e) => seen.push(e.type) });
      expect(seen).toEqual(["ok"]);
    });

    it("rejects with the server's reason when the request is refused", async () => {
      // A 422 or 503 before streaming starts is a normal JSON error.
      fetch.mockResolvedValue(fail(422, { detail: "question cannot be empty" }));
      await expect(api.askDocs("Q", {})).rejects.toThrow("question cannot be empty");
    });

    it("explains an unreachable backend and lets an abort through unchanged", async () => {
      // A network failure gets the usual hint; an AbortError is the caller's own stop and stays as it is.
      fetch.mockRejectedValue(new TypeError("Failed to fetch"));
      await expect(api.askDocs("Q", {})).rejects.toThrow(/Cannot reach the backend/);
      fetch.mockRejectedValue(Object.assign(new Error("aborted"), { name: "AbortError" }));
      await expect(api.askDocs("Q", {})).rejects.toMatchObject({ name: "AbortError" });
    });
  });

  it("addReply posts the draft text and the source document ids", async () => {
    // The body carries everything the backend needs to save a pending draft.
    fetch.mockResolvedValue(ok({ reply_id: 3 }));
    await api.addReply(12, "Refunds take 30 days.", [7, 9]);
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets/12/replies");
    expect(fetch.mock.calls[0][1].method).toBe("POST");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ draft: "Refunds take 30 days.", source_doc_ids: [7, 9] });
  });

  it("createTicket defers automatic triage only when asked, and autoTriage posts to the ticket", async () => {
    // The page defers when files are attached so Claude sees them.
    fetch.mockResolvedValue(ok({ id: 1 }));
    await api.createTicket({ subject: "s" });
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets");
    await api.createTicket({ subject: "s" }, { defer: true });
    expect(fetch.mock.calls[1][0]).toBe("/api/tickets?defer_triage=true");
    await api.autoTriage(4);
    expect(fetch.mock.calls[2][0]).toBe("/api/tickets/4/auto-triage");
    expect(fetch.mock.calls[2][1].method).toBe("POST");
  });

  it("addAttachment sends the file and consent as a form, and deleteAttachment deletes by id", async () => {
    // Multipart, so no JSON content type; the server knows who is signed in from the cookie.
    fetch.mockResolvedValue(ok({ id: 2 }));
    const file = new File(["x"], "a.png", { type: "image/png" });
    await api.addAttachment(3, file, true);
    const [url, opts] = fetch.mock.calls[0];
    expect(url).toBe("/api/tickets/3/attachments");
    expect(opts.body.get("file")).toBe(file);
    expect(opts.body.has("reviewer")).toBe(false);
    expect(opts.body.get("allow_ai")).toBe("true");
    expect(opts.headers).toEqual({});
    await api.addAttachment(3, file, false);
    expect(fetch.mock.calls[1][1].body.get("allow_ai")).toBe("false");
    await api.deleteAttachment(2);
    expect(fetch.mock.calls[2][0]).toBe("/api/attachments/2");
    expect(fetch.mock.calls[2][1].method).toBe("DELETE");
  });

  it("approve and reject send no reviewer name: the server uses the signed-in user", async () => {
    fetch.mockResolvedValue(ok({}));
    await api.approve(5, "edited");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ edited_draft: "edited" });
    await api.reject(5);
    expect(fetch.mock.calls[1][0]).toBe("/api/replies/5/reject");
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({});
  });

  it("signs in, signs out and reads the current user", async () => {
    fetch.mockResolvedValue(ok({ id: 1 }));
    await api.login("anita.ops", "pw", true);
    expect(fetch.mock.calls[0][0]).toBe("/api/auth/login");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ username: "anita.ops", password: "pw", keep_signed_in: true });
    await api.logout();
    expect(fetch.mock.calls[1][0]).toBe("/api/auth/logout");
    await api.me();
    expect(fetch.mock.calls[2][0]).toBe("/api/auth/me");
  });

  it("calls the unauthorized handler on a 401, except when signing in or checking who is signed in", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetch.mockResolvedValue(fail(401, { detail: "Sign in required" }));
    await expect(api.tickets()).rejects.toThrow("Sign in required");
    expect(handler).toHaveBeenCalledTimes(1);
    await expect(api.login("a", "b", false)).rejects.toThrow();
    await expect(api.me()).rejects.toThrow();
    expect(handler).toHaveBeenCalledTimes(1);
    setUnauthorizedHandler(() => {});
  });

  it("uploads files as multipart without forcing a JSON content type", async () => {
    fetch.mockResolvedValue(ok({ id: 4 }));
    const file = new File(["hello"], "a.txt", { type: "text/plain" });
    await api.uploadDocument(file, "  My title ");
    const [url, opts] = fetch.mock.calls[0];
    expect(url).toBe("/api/documents/upload");
    expect(opts.method).toBe("POST");
    expect(opts.body).toBeInstanceOf(FormData);
    expect(opts.body.get("file").name).toBe("a.txt");
    expect(opts.body.get("title")).toBe("My title");
    expect(opts.headers["Content-Type"]).toBeUndefined();
  });

  it("omits the title field when none is given", async () => {
    fetch.mockResolvedValue(ok({ id: 4 }));
    await api.uploadDocument(new File(["x"], "a.txt"), "   ");
    expect(fetch.mock.calls[0][1].body.has("title")).toBe(false);
  });

  it("uses DELETE for documents", async () => {
    fetch.mockResolvedValue(ok({ deleted: 3 }));
    await api.deleteDocument(3);
    expect(fetch.mock.calls[0][1].method).toBe("DELETE");
  });

  it("shows string error details from the server", async () => {
    fetch.mockResolvedValue(fail(409, { detail: "reply already sent" }));
    await expect(api.approve(1)).rejects.toThrow("reply already sent");
  });

  it("formats FastAPI validation errors readably", async () => {
    fetch.mockResolvedValue(fail(422, { detail: [
      { loc: ["body", "customer_email"], msg: "String should match pattern" },
      { loc: ["body", "subject"], msg: "String should have at least 1 character" },
    ] }));
    await expect(api.createTicket({})).rejects.toThrow(
      "customer_email: String should match pattern; subject: String should have at least 1 character");
  });

  it("falls back to the status text, then a generic message, for non-JSON errors", async () => {
    fetch.mockResolvedValue({ ok: false, status: 500, statusText: "Internal Server Error", json: async () => { throw new Error("html"); } });
    await expect(api.tickets()).rejects.toThrow("Internal Server Error");
    fetch.mockResolvedValue({ ok: false, status: 502, statusText: "", json: async () => { throw new Error("html"); } });
    await expect(api.tickets()).rejects.toThrow("Request failed (502)");
  });

  it("explains when the backend is unreachable", async () => {
    fetch.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(api.tickets()).rejects.toThrow("Cannot reach the backend");
  });

  it("calls the auto-reply settings and the cancel and edit routes with the right method and body", async () => {
    fetch.mockResolvedValue(ok({}));
    await api.autoReplySettings();
    await api.setAutoReply(true);
    await api.cancelAutoReply(70);
    await api.editAutoReply(70, "New text");
    const calls = fetch.mock.calls.map(([url, o]) => [url, o.method || "GET", o.body && JSON.parse(o.body)]);
    expect(calls).toEqual([
      ["/api/settings/auto-reply", "GET", undefined],
      ["/api/settings/auto-reply", "PUT", { enabled: true }],
      ["/api/auto-replies/70/cancel", "POST", {}],
      ["/api/auto-replies/70/edit", "POST", { text: "New text" }],
    ]);
  });

  it("calls the AI follow-up settings routes", async () => {
    fetch.mockResolvedValue(ok({}));
    await api.reopenFollowupSettings();
    await api.setReopenFollowup(false);
    const calls = fetch.mock.calls.map(([url, o]) => [url, o.method || "GET", o.body && JSON.parse(o.body)]);
    expect(calls).toEqual([["/api/settings/reopen-followup", "GET", undefined], ["/api/settings/reopen-followup", "PUT", { enabled: false }]]);
  });

  it("calls the auto-draft settings routes", async () => {
    fetch.mockResolvedValue(ok({}));
    await api.autoDraftSettings();
    await api.setAutoDraft(false);
    const calls = fetch.mock.calls.map(([url, o]) => [url, o.method || "GET", o.body && JSON.parse(o.body)]);
    expect(calls).toEqual([["/api/settings/auto-draft", "GET", undefined], ["/api/settings/auto-draft", "PUT", { enabled: false }]]);
  });
});
