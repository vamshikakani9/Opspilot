import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, setUnauthorizedHandler } from "../api.js";
import App from "../App.jsx";
import Analytics from "../pages/Analytics.jsx";
import Documents from "../pages/Documents.jsx";

vi.mock("../api.js", () => ({
  api: {
    customers: vi.fn(), team: vi.fn(), portalTickets: vi.fn(), portalTicket: vi.fn(), portalCreate: vi.fn(), health: vi.fn(), backlogStatus: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), documents: vi.fn(), askDocs: vi.fn(), addReply: vi.fn(), steps: vi.fn(), createDocument: vi.fn(),
    deleteDocument: vi.fn(), uploadDocument: vi.fn(), outbox: vi.fn(), outboxNotices: vi.fn(), actionSettings: vi.fn(), audit: vi.fn(), usage: vi.fn(), ask: vi.fn(),
    me: vi.fn(), login: vi.fn(), logout: vi.fn(), autoReplySettings: vi.fn(), setAutoReply: vi.fn(), autoDraftSettings: vi.fn(), setAutoDraft: vi.fn(), reopenFollowupSettings: vi.fn(), setReopenFollowup: vi.fn(),
  },
  setUnauthorizedHandler: vi.fn(),
}));

const HEALTHY = { database: true, anthropic_key: true, model: "claude-sonnet-5-5", outbound_transport: "mock" };
const USAGE = {
  totals: { requests: 2, total_tokens: 1500, cost_usd: 0.0054, avg_latency_ms: 120, errors: 1 },
  by_feature: [{ feature: "triage", requests: 2, total_tokens: 1500, cost_usd: 0.0054, avg_latency_ms: 120, errors: 1 }],
  by_model: [], daily: [{ day: "2026-01-01", requests: 2, total_tokens: 1500, cost_usd: 0.0054 }],
  recent_errors: [{ created_at: "2026-01-01", feature: "triage", error: "RateLimitError: boom" }],
};

beforeEach(() => {
  api.customers.mockResolvedValue([]);
  api.team.mockResolvedValue([]);
  localStorage.removeItem("opspilot.tab");
  api.me.mockResolvedValue({ id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" });
  api.health.mockResolvedValue(HEALTHY);
  api.tickets.mockResolvedValue([]);
  api.backlogStatus.mockResolvedValue({ running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [] });
  api.documents.mockResolvedValue([]);
  api.outbox.mockResolvedValue([]);
  api.outboxNotices.mockResolvedValue([]);
  api.actionSettings.mockResolvedValue({});
  api.audit.mockResolvedValue([]);
  api.usage.mockResolvedValue(USAGE);
});

const LEAD = { id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" };
const SPECIALIST = { id: 1, username: "anita.ops", display_name: "Anita Rao", role: "ops_specialist" };
const CUSTOMER = { id: 9, username: "priya.cust", display_name: "Priya Raman", role: "customer" };

/** Renders the app signed in as the ops lead and waits for the sidebar. */
const shell = async () => {
  const view = render(<App />);
  await screen.findByRole("button", { name: "Tickets" });
  return view;
};

describe("App shell", () => {
  it("shows no banner when everything is healthy", async () => {
    await shell();
    await waitFor(() => expect(api.health).toHaveBeenCalled());
    expect(screen.queryByText(/ANTHROPIC_API_KEY/)).toBeNull();
    expect(screen.queryByText(/database is unavailable/i)).toBeNull();
  });

  it("warns when there is no API key", async () => {
    api.health.mockResolvedValue({ ...HEALTHY, anthropic_key: false });
    await shell();
    expect(await screen.findByText(/No ANTHROPIC_API_KEY in \.env/)).toBeTruthy();
  });

  it("warns when the database is down", async () => {
    api.health.mockResolvedValue({ ...HEALTHY, database: false });
    await shell();
    expect(await screen.findByText(/The database is unavailable/)).toBeTruthy();
  });

  it("shows connection status in the sidebar", async () => {
    await shell();
    expect(await screen.findByText("AI connected")).toBeTruthy();
    expect(screen.getByText("SQL Server connected")).toBeTruthy();
  });

  it("says when Claude or the database is not available", async () => {
    api.health.mockResolvedValue({ ...HEALTHY, anthropic_key: false, database: false });
    await shell();
    expect(await screen.findByText("AI not configured")).toBeTruthy();
    expect(screen.getByText("SQL Server unavailable")).toBeTruthy();
  });

  it("groups the pages as in the design and marks the open page", async () => {
    await shell();
    for (const group of ["Support", "Knowledge", "Insights", "System"]) expect(screen.getByText(group)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Tickets" }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(screen.getByRole("button", { name: "Audit log" }));
    expect(await screen.findByRole("heading", { name: "Audit log" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Audit log" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("button", { name: "Tickets" }).getAttribute("aria-current")).toBeNull();
  });

  it("shows the connection error when the backend is unreachable", async () => {
    api.health.mockRejectedValue(new Error("Cannot reach the backend. Is it running on port 8000?"));
    await shell();
    expect(await screen.findByText(/Cannot reach the backend/)).toBeTruthy();
  });

  it("switches between tabs and remembers the last one", async () => {
    const { unmount } = await shell();
    fireEvent.click(screen.getByText("Documents"));
    expect(await screen.findByText("Knowledge base")).toBeTruthy();
    fireEvent.click(screen.getByText("Outbox"));
    expect(await screen.findByText("No messages sent yet. Approve a draft to see it here.")).toBeTruthy();
    fireEvent.click(screen.getByText("Audit log"));
    expect(await screen.findByText("Nothing logged yet.")).toBeTruthy();
    unmount();
    render(<App />);
    expect(await screen.findByText("Nothing logged yet.")).toBeTruthy();
  });

  it("opens Ask Docs from the sidebar and its upload button leads to the Documents page", async () => {
    // Ask Docs sits in the Knowledge group; its knowledge base card jumps to where files are uploaded.
    await shell();
    fireEvent.click(screen.getByText("Ask Docs"));
    expect(await screen.findByText("Answers come only from your uploaded documents, with sources.")).toBeTruthy();
    fireEvent.click(screen.getByText("Upload documents"));
    expect(await screen.findByText("Upload a file")).toBeTruthy();
  });

  it("goes from an Ask Docs answer to the ticket it was added to", async () => {
    // "Use in a reply" then "Open ticket" lands on that ticket's page, ready to review the new draft.
    const ticket = { id: 12, subject: "Refund for annual plan", status: "triaged", customer_email: "a@x.com", created_at: "2026-01-01T00:00:00", body: "Please refund", replies: [], priority: null, category: null };
    api.tickets.mockResolvedValue([ticket]);
    api.ticket.mockResolvedValue(ticket);
    api.steps.mockResolvedValue([]);
    api.addReply.mockResolvedValue({ reply_id: 5, ticket_id: 12 });
    api.askDocs.mockImplementation(async (q, { onEvent }) => {
      onEvent({ type: "documents", documents: [{ n: 1, id: 7, title: "Refund policy" }] });
      onEvent({ type: "done", answer: "30 days [1].", found: true, sources: [{ n: 1, id: 7, title: "Refund policy" }], warning: null, seconds: 1 });
    });
    await shell();
    fireEvent.click(screen.getByText("Ask Docs"));
    fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "Refund window?" } });
    fireEvent.click(screen.getByText("Ask"));
    fireEvent.click(await screen.findByText("Use in a reply"));
    fireEvent.change(await screen.findByLabelText("Add to which ticket?"), { target: { value: "12" } });
    fireEvent.click(screen.getByText("Add to draft"));
    await waitFor(() => expect(api.addReply).toHaveBeenCalledWith(12, "30 days.", [7]));
    fireEvent.click(await screen.findByText("Open ticket"));
    expect(await screen.findByText("#12 · Refund for annual plan")).toBeTruthy();
  });

  it("renders the usage dashboard numbers", async () => {
    await shell();
    fireEvent.click(screen.getByText("Usage"));
    expect(await screen.findByText("$0.005", { selector: "strong" })).toBeTruthy();
    expect(screen.getByText("1.5k", { selector: "strong" })).toBeTruthy();
    expect(screen.getByText("Total AI cost")).toBeTruthy();
  });
});

describe("Signing in and roles", () => {
  const typeCredentials = (name = "anita.ops", password = "pw") => {
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: name } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  };

  it("shows the sign-in page when nobody is signed in and keeps the app hidden", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in to OpsPilot" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Tickets" })).toBeNull();
  });

  it("leaves out sign-in options that are not built (passkey, SSO, password reset)", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    render(<App />);
    await screen.findByLabelText("Username");
    for (const text of [/passkey/i, /sso/i, /forgot password/i]) expect(screen.queryByText(text)).toBeNull();
  });

  it("signs in with the typed username and password and opens the app", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    api.login.mockResolvedValue(SPECIALIST);
    render(<App />);
    await screen.findByLabelText("Username");
    typeCredentials(" anita.ops ", "secret");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(api.login).toHaveBeenCalledWith("anita.ops", "secret", false));
    expect(await screen.findByRole("button", { name: "Tickets" })).toBeTruthy();
    expect(screen.getByText("Anita Rao")).toBeTruthy();
    expect(screen.getByText("Specialist")).toBeTruthy();
  });

  it("sends keep-signed-in only when it is ticked, and starts unticked", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    api.login.mockResolvedValue(SPECIALIST);
    render(<App />);
    await screen.findByLabelText("Username");
    const box = screen.getByLabelText(/Keep me signed in/);
    expect(box.checked).toBe(false);
    fireEvent.click(box);
    typeCredentials();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(api.login).toHaveBeenCalledWith("anita.ops", "pw", true));
  });

  it("shows the server's message when sign-in fails and stays on the page", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    api.login.mockRejectedValue(new Error("Username or password is incorrect"));
    render(<App />);
    await screen.findByLabelText("Username");
    typeCredentials("anita.ops", "wrong");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Username or password is incorrect");
    expect(screen.getByRole("button", { name: "Sign in" }).disabled).toBe(false);
  });

  it("asks for both fields before calling the server", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    render(<App />);
    await screen.findByLabelText("Username");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Enter your username and password.");
    expect(api.login).not.toHaveBeenCalled();
  });

  it("shows and hides the password on request", async () => {
    api.me.mockRejectedValue(new Error("Sign in required"));
    render(<App />);
    const pw = await screen.findByLabelText("Password");
    expect(pw.type).toBe("password");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(pw.type).toBe("text");
    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(pw.type).toBe("password");
  });

  it("returns to the sign-in page when the server ends the session", async () => {
    await shell();
    expect(setUnauthorizedHandler).toHaveBeenCalled();
    act(() => setUnauthorizedHandler.mock.calls.at(-1)[0]());
    expect(await screen.findByRole("heading", { name: "Sign in to OpsPilot" })).toBeTruthy();
  });

  it("signs out on the server and returns to the sign-in page", async () => {
    api.logout.mockResolvedValue({ signed_out: true });
    await shell();
    expect(screen.getByText("Sara Thomas")).toBeTruthy();
    expect(screen.getByText("Ops lead")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(api.logout).toHaveBeenCalled());
    expect(await screen.findByRole("heading", { name: "Sign in to OpsPilot" })).toBeTruthy();
  });

  it("shows a specialist only Tickets, Outbox, Documents and Ask Docs, and Documents as read only", async () => {
    api.me.mockResolvedValue(SPECIALIST);
    api.documents.mockResolvedValue([{ id: 3, title: "Refund Policy", content: "30 days.", created_at: "2026-01-01T00:00:00" }]);
    render(<App />);
    await screen.findByRole("button", { name: "Tickets" });
    for (const name of ["Analytics", "Usage", "Audit log"]) expect(screen.queryByRole("button", { name })).toBeNull();
    for (const name of ["Tickets", "Outbox", "Documents", "Ask Docs"]) expect(screen.getByRole("button", { name })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Documents" }));
    expect(await screen.findByText("Refund Policy")).toBeTruthy();
    expect(screen.queryByText("Add document")).toBeNull();
    expect(screen.queryByText("Upload a file")).toBeNull();
    expect(screen.queryByText("Delete")).toBeNull();
  });

  it("shows AI Health under Insights to a specialist as well as the lead, and it opens read-only with no controls", async () => {
    api.aiHealth = vi.fn().mockResolvedValue({ period: "7d", label: "Last 7 days (UTC)", min_sample: 10, summary: "Not enough data yet to judge the AI", attention: [], empty: true, measuring_since: null, tiles: [], waiting: [], by_version: [], hold_reasons: [], handoff_reasons: [], response_times: [] });
    api.me.mockResolvedValue(SPECIALIST);
    const { unmount } = render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "AI Health" }));
    expect(await screen.findByRole("heading", { name: "AI Health" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Usage" })).toBeNull();
    unmount();
    api.me.mockResolvedValue({ id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" });
    render(<App />);
    expect(await screen.findByRole("button", { name: "AI Health" })).toBeTruthy();
  });

  it("does not open a lead-only page for a specialist even if it was the last page used", async () => {
    localStorage.setItem("opspilot.tab", "audit");
    api.me.mockResolvedValue(SPECIALIST);
    render(<App />);
    await screen.findByRole("button", { name: "Tickets" });
    expect(screen.getByRole("button", { name: "Tickets" }).getAttribute("aria-current")).toBe("page");
    expect(api.audit).not.toHaveBeenCalled();
  });

  it("shows the ops lead every page", async () => {
    await shell();
    for (const name of ["Tickets", "Outbox", "Documents", "Ask Docs", "Analytics", "Usage", "Audit log"]) expect(screen.getByRole("button", { name })).toBeTruthy();
  });

  it("shows a customer only the portal, never the support app", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.portalTickets.mockResolvedValue([]);
    render(<App />);
    expect(await screen.findByText("Hello, Priya")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Tickets" })).toBeNull();
    expect(api.tickets).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "Your support tickets" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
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
