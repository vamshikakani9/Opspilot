import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import Analytics from "../pages/Analytics.jsx";
import Documents from "../pages/Documents.jsx";

vi.mock("../api.js", () => ({
  api: {
    health: vi.fn(), backlogStatus: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), documents: vi.fn(), askDocs: vi.fn(), addReply: vi.fn(), steps: vi.fn(), createDocument: vi.fn(),
    deleteDocument: vi.fn(), uploadDocument: vi.fn(), outbox: vi.fn(), audit: vi.fn(), usage: vi.fn(), ask: vi.fn(),
  },
}));

const HEALTHY = { database: true, anthropic_key: true, model: "claude-sonnet-5-5", outbound_transport: "mock" };
const USAGE = {
  totals: { requests: 2, total_tokens: 1500, cost_usd: 0.0054, avg_latency_ms: 120, errors: 1 },
  by_feature: [{ feature: "triage", requests: 2, total_tokens: 1500, cost_usd: 0.0054, avg_latency_ms: 120, errors: 1 }],
  by_model: [], daily: [{ day: "2026-01-01", requests: 2, total_tokens: 1500, cost_usd: 0.0054 }],
  recent_errors: [{ created_at: "2026-01-01", feature: "triage", error: "RateLimitError: boom" }],
};

beforeEach(() => {
  api.health.mockResolvedValue(HEALTHY);
  api.tickets.mockResolvedValue([]);
  api.backlogStatus.mockResolvedValue({ running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [] });
  api.documents.mockResolvedValue([]);
  api.outbox.mockResolvedValue([]);
  api.audit.mockResolvedValue([]);
  api.usage.mockResolvedValue(USAGE);
});

describe("App shell", () => {
  it("shows no banner when everything is healthy", async () => {
    render(<App />);
    await waitFor(() => expect(api.health).toHaveBeenCalled());
    expect(screen.queryByText(/ANTHROPIC_API_KEY/)).toBeNull();
    expect(screen.queryByText(/database is unavailable/i)).toBeNull();
  });

  it("warns when there is no API key", async () => {
    api.health.mockResolvedValue({ ...HEALTHY, anthropic_key: false });
    render(<App />);
    expect(await screen.findByText(/No ANTHROPIC_API_KEY in \.env/)).toBeTruthy();
  });

  it("warns when the database is down", async () => {
    api.health.mockResolvedValue({ ...HEALTHY, database: false });
    render(<App />);
    expect(await screen.findByText(/The database is unavailable/)).toBeTruthy();
  });

  it("shows connection status in the sidebar", async () => {
    render(<App />);
    expect(await screen.findByText("Claude API connected")).toBeTruthy();
    expect(screen.getByText("SQL Server connected")).toBeTruthy();
  });

  it("says when Claude or the database is not available", async () => {
    api.health.mockResolvedValue({ ...HEALTHY, anthropic_key: false, database: false });
    render(<App />);
    expect(await screen.findByText("Claude API not configured")).toBeTruthy();
    expect(screen.getByText("SQL Server unavailable")).toBeTruthy();
  });

  it("groups the audit and delivery pages under System and marks the open page", async () => {
    render(<App />);
    expect(screen.getByText("System")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Tickets" }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(screen.getByRole("button", { name: "Audit" }));
    expect(await screen.findByText("Audit log")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Audit" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("button", { name: "Tickets" }).getAttribute("aria-current")).toBeNull();
  });

  it("shows the connection error when the backend is unreachable", async () => {
    api.health.mockRejectedValue(new Error("Cannot reach the backend. Is it running on port 8000?"));
    render(<App />);
    expect(await screen.findByText(/Cannot reach the backend/)).toBeTruthy();
  });

  it("switches between tabs and remembers the last one", async () => {
    const { unmount } = render(<App />);
    fireEvent.click(screen.getByText("Documents"));
    expect(await screen.findByText("Knowledge base")).toBeTruthy();
    fireEvent.click(screen.getByText("Outbox"));
    expect(await screen.findByText("No messages sent yet. Approve a draft to see it here.")).toBeTruthy();
    fireEvent.click(screen.getByText("Audit"));
    expect(await screen.findByText("Nothing logged yet.")).toBeTruthy();
    unmount();
    render(<App />);
    expect(await screen.findByText("Audit log")).toBeTruthy();
  });

  it("opens Ask Docs from the sidebar and its upload button leads to the Documents page", async () => {
    // Ask Docs sits between Documents and Analytics; its knowledge base card jumps to where files are uploaded.
    render(<App />);
    fireEvent.click(screen.getByText("Ask Docs"));
    expect(await screen.findByText("Answers come only from your uploaded documents, with sources.")).toBeTruthy();
    fireEvent.click(screen.getByText("Upload documents"));
    expect(await screen.findByText("Upload a file")).toBeTruthy();
  });

  it("goes from an Ask Docs answer to the ticket it was added to", async () => {
    // "Use in a reply" then "Open ticket" lands on that ticket's page, ready to review the new draft.
    localStorage.setItem("opspilot.reviewer", "Sam");   // stored as plain text; removed again below so other tests start clean
    const ticket = { id: 12, subject: "Refund for annual plan", status: "triaged", customer_email: "a@x.com", created_at: "2026-01-01T00:00:00", body: "Please refund", replies: [], priority: null, category: null };
    api.tickets.mockResolvedValue([ticket]);
    api.ticket.mockResolvedValue(ticket);
    api.steps.mockResolvedValue([]);
    api.addReply.mockResolvedValue({ reply_id: 5, ticket_id: 12 });
    api.askDocs.mockImplementation(async (q, { onEvent }) => {
      onEvent({ type: "documents", documents: [{ n: 1, id: 7, title: "Refund policy" }] });
      onEvent({ type: "done", answer: "30 days [1].", found: true, sources: [{ n: 1, id: 7, title: "Refund policy" }], warning: null, seconds: 1 });
    });
    render(<App />);
    fireEvent.click(screen.getByText("Ask Docs"));
    fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "Refund window?" } });
    fireEvent.click(screen.getByText("Ask"));
    fireEvent.click(await screen.findByText("Use in a reply"));
    fireEvent.change(await screen.findByLabelText("Add to which ticket?"), { target: { value: "12" } });
    fireEvent.click(screen.getByText("Add to draft"));
    await waitFor(() => expect(api.addReply).toHaveBeenCalledWith(12, "Sam", "30 days.", [7]));
    fireEvent.click(await screen.findByText("Open ticket"));
    expect(await screen.findByText("#12 · Refund for annual plan")).toBeTruthy();
    localStorage.removeItem("opspilot.reviewer");
  });

  it("stores the reviewer name when the field loses focus", () => {
    render(<App />);
    const input = screen.getByPlaceholderText("Your name");
    fireEvent.change(input, { target: { value: "Sam" } });
    expect(localStorage.getItem("opspilot.reviewer")).toBeNull();
    fireEvent.blur(input);
    expect(localStorage.getItem("opspilot.reviewer")).toBe("Sam");
  });

  it("renders the usage dashboard numbers", async () => {
    render(<App />);
    fireEvent.click(screen.getByText("Usage"));
    expect(await screen.findByText("$0.0054", { selector: "strong" })).toBeTruthy();
    expect(screen.getByText("1,500", { selector: "strong" })).toBeTruthy();
    expect(screen.getByText(/RateLimitError: boom/)).toBeTruthy();
  });
});

describe("Documents page", () => {
  const DOC = { id: 3, title: "Refund Policy", content: "30 days.", created_at: "2026-01-01T00:00:00" };

  it("lists documents", async () => {
    api.documents.mockResolvedValue([DOC]);
    render(<Documents />);
    expect(await screen.findByText("Refund Policy")).toBeTruthy();
    expect(screen.getByText("30 days.")).toBeTruthy();
  });

  it("adds a document and clears the form", async () => {
    api.createDocument.mockResolvedValue({ id: 4 });
    render(<Documents />);
    fireEvent.change(screen.getByPlaceholderText("Title"), { target: { value: "Warranty" } });
    fireEvent.change(screen.getByPlaceholderText("Content"), { target: { value: "12 months." } });
    fireEvent.click(screen.getByText("Add"));
    await waitFor(() => expect(api.createDocument).toHaveBeenCalledWith({ title: "Warranty", content: "12 months." }));
    await waitFor(() => expect(screen.getByPlaceholderText("Title").value).toBe(""));
  });

  it("deletes only after confirmation", async () => {
    api.documents.mockResolvedValue([DOC]);
    api.deleteDocument.mockResolvedValue({ deleted: 3 });
    render(<Documents />);
    await screen.findByText("Refund Policy");
    vi.spyOn(window, "confirm").mockReturnValueOnce(false);
    fireEvent.click(screen.getByText("Delete"));
    expect(api.deleteDocument).not.toHaveBeenCalled();
    vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(api.deleteDocument).toHaveBeenCalledWith(3));
  });

  const pick = (name = "policy.txt") => {
    const file = new File(["Refunds take 5 days."], name, { type: "text/plain" });
    fireEvent.change(screen.getByLabelText("File"), { target: { files: [file] } });
    return file;
  };

  it("offers Word documents for upload and says so", () => {
    render(<Documents />);
    expect(screen.getByLabelText("File").getAttribute("accept")).toContain(".docx");
    expect(screen.getByText(/Word documents \(\.docx\)/)).toBeTruthy();
  });

  it("keeps Upload disabled until a file is chosen", () => {
    render(<Documents />);
    expect(screen.getByText("Upload").disabled).toBe(true);
    pick();
    expect(screen.getByText("Upload").disabled).toBe(false);
  });

  it("uploads the chosen file with the optional title, then resets the form", async () => {
    api.uploadDocument.mockResolvedValue({ id: 8 });
    render(<Documents />);
    const file = pick("refund_policy.md");
    fireEvent.change(screen.getByPlaceholderText(/Title \(optional/), { target: { value: "Refunds" } });
    fireEvent.click(screen.getByText("Upload"));
    await waitFor(() => expect(api.uploadDocument).toHaveBeenCalledWith(file, "Refunds"));
    await waitFor(() => expect(screen.getByText("Upload").disabled).toBe(true));
    expect(screen.getByPlaceholderText(/Title \(optional/).value).toBe("");
    expect(api.documents.mock.calls.length).toBeGreaterThan(1);
  });

  it("shows the server's reason when an upload is rejected and keeps the file selected", async () => {
    api.uploadDocument.mockRejectedValue(new Error("Unsupported file type '.exe'. Supported: .csv, .json"));
    render(<Documents />);
    pick("setup.exe");
    fireEvent.click(screen.getByText("Upload"));
    expect(await screen.findByText(/Unsupported file type/)).toBeTruthy();
    expect(screen.getByText("Upload").disabled).toBe(false);
  });

  it("warns when an added document looks like instructions to the AI, and clears the warning on the next clean one", async () => {
    api.createDocument.mockResolvedValueOnce({ id: 5, title: "Odd doc", security_flags: ["tells the AI to ignore its instructions"] });
    render(<Documents />);
    const add = () => {
      fireEvent.change(screen.getByPlaceholderText("Title"), { target: { value: "T" } });
      fireEvent.change(screen.getByPlaceholderText("Content"), { target: { value: "C" } });
      fireEvent.click(screen.getByText("Add"));
    };
    add();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain('"Odd doc" was saved');
    expect(alert.textContent).toContain("it tells the AI to ignore its instructions");
    api.createDocument.mockResolvedValueOnce({ id: 6, title: "Fine doc", security_flags: [] });
    add();
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("warns about a flagged upload too", async () => {
    api.uploadDocument.mockResolvedValue({ id: 9, title: "evil file", security_flags: ["asks the AI to reveal its prompt or instructions"] });
    render(<Documents />);
    pick("evil.txt");
    fireEvent.click(screen.getByText("Upload"));
    expect((await screen.findByRole("alert")).textContent).toContain('"evil file" was saved');
  });

  it("shows add failures", async () => {
    api.createDocument.mockRejectedValue(new Error("title: String should have at least 1 character"));
    render(<Documents />);
    fireEvent.change(screen.getByPlaceholderText("Title"), { target: { value: "x" } });
    fireEvent.change(screen.getByPlaceholderText("Content"), { target: { value: "y" } });
    fireEvent.click(screen.getByText("Add"));
    expect(await screen.findByText(/at least 1 character/)).toBeTruthy();
  });
});


describe("Analytics page", () => {
  const ask = async (q = "how many tickets?") => {
    fireEvent.change(screen.getByPlaceholderText(/e\.g\./), { target: { value: q } });
    fireEvent.click(screen.getByText("Ask"));
  };

  it("shows the answer and hides the generated SQL until asked for", async () => {
    api.ask.mockResolvedValue({ answer: "13 tickets.", queries: [{ sql: "SELECT COUNT(*) FROM tickets", ok: true }] });
    render(<Analytics />);
    await ask();
    expect(await screen.findByText("13 tickets.")).toBeTruthy();
    expect(screen.queryByText(/SELECT COUNT/)).toBeNull();
    fireEvent.click(screen.getByText("Show generated SQL"));
    expect(screen.getByText(/SELECT COUNT\(\*\) FROM tickets/)).toBeTruthy();
    expect(screen.getByText(/-- read-only query SELECT COUNT/)).toBeTruthy();   // the browser folds the newline
    fireEvent.click(screen.getByText("Hide generated SQL"));
    expect(screen.queryByText(/SELECT COUNT/)).toBeNull();
  });

  it("numbers several queries and labels one that was rejected", async () => {
    api.ask.mockResolvedValue({ answer: "ok", queries: [{ sql: "SELECT 1", ok: true }, { sql: "SELECT * FROM audit_log", ok: false }] });
    render(<Analytics />);
    await ask();
    fireEvent.click(await screen.findByText("Show generated SQL"));
    expect(screen.getByText(/-- read-only query 1 SELECT 1/)).toBeTruthy();
    expect(screen.getByText(/-- read-only query 2 \(rejected or failed\) SELECT \* FROM audit_log/)).toBeTruthy();
  });

  it("offers no SQL button when no query ran or the backend sends none", async () => {
    api.ask.mockResolvedValueOnce({ answer: "I do not need data for that.", queries: [] });
    api.ask.mockResolvedValueOnce({ answer: "older backend" });
    render(<Analytics />);
    await ask("hi");
    await screen.findByText("I do not need data for that.");
    await ask("again");
    await screen.findByText("older backend");
    expect(screen.queryByText("Show generated SQL")).toBeNull();
  });

  it("shows a failed question as an error without a SQL button", async () => {
    api.ask.mockRejectedValue(new Error("Claude is not configured"));
    render(<Analytics />);
    await ask();
    expect(await screen.findByText("Error: Claude is not configured")).toBeTruthy();
    expect(screen.queryByText("Show generated SQL")).toBeNull();
  });
});
