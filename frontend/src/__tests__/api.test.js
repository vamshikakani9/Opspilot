import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";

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

  it("updateTicket patches only the given fields, with the reviewer", async () => {
    fetch.mockResolvedValue(ok({ id: 7 }));
    await api.updateTicket(7, "Sam", { priority: "high" });
    expect(fetch.mock.calls[0][0]).toBe("/api/tickets/7");
    expect(fetch.mock.calls[0][1].method).toBe("PATCH");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ reviewer: "Sam", priority: "high" });
  });

  it("approve and reject include the reviewer", async () => {
    fetch.mockResolvedValue(ok({}));
    await api.approve(5, "Sam", "edited");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ reviewer: "Sam", edited_draft: "edited" });
    await api.reject(5, "Sam");
    expect(fetch.mock.calls[1][0]).toBe("/api/replies/5/reject");
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ reviewer: "Sam" });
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
    await expect(api.approve(1, "Sam")).rejects.toThrow("reply already sent");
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
});
