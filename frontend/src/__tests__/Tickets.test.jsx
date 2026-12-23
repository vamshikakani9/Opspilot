import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Tickets from "../pages/Tickets.jsx";

const LEAD = { id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" };

vi.mock("../api.js", () => ({
  api: {
    customers: vi.fn(), team: vi.fn(), health: vi.fn(), backlogStatus: vi.fn(), startBacklog: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), createTicket: vi.fn(), triage: vi.fn(),
    draft: vi.fn(), approve: vi.fn(), reject: vi.fn(), regenerate: vi.fn(), updateTicket: vi.fn(),
  },
}));

const T1 = { id: 1, subject: "Refund please", customer_email: "ann@x.com", created_at: "2026-01-01T00:00:00", status: "new", priority: null, category: null, sentiment: null, body: "I want my money back" };
const T2 = { id: 2, subject: "Login broken", customer_email: "bob@x.com", created_at: "2026-01-02T00:00:00", status: "triaged", priority: "high", category: "account", sentiment: "negative", body: "cannot sign in" };
const T3 = { id: 3, subject: "Invoice question", customer_email: "cy@x.com", created_at: "2026-01-03T00:00:00", status: "drafted", priority: "low", category: "billing", sentiment: "positive", body: "what is INV-9" };
const T4 = { id: 4, subject: "Old thing", customer_email: "di@x.com", created_at: "2026-01-04T00:00:00", status: "resolved", priority: "urgent", category: "other", sentiment: "neutral", body: "done" };
const IDLE = { running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [], started_at: null, finished_at: null };
const job = (over) => ({ ...IDLE, total: 5, started_at: "2026-01-01T00:00:00", ...over });
const detail = (replies = []) => ({ ...T1, body: "I want my money back", replies });
const PENDING = { id: 5, status: "pending", draft: "Hello Ann", reviewer: null };

beforeEach(() => {
  api.customers.mockResolvedValue([]);
  api.team.mockResolvedValue([]);
  api.tickets.mockResolvedValue([T1, T2]);
  api.ticket.mockResolvedValue(detail([PENDING]));
  api.steps.mockResolvedValue([]);
  api.backlogStatus.mockResolvedValue(IDLE);
  api.health.mockResolvedValue({ database: true, anthropic_key: true, auto_triage: true });
});

const open = async (title = "Refund please") => {
  fireEvent.click(await screen.findByText(title));
  await screen.findByText("Conversation");
};
const stat = (label) => {
  const tile = [...document.querySelectorAll(".tk-kpi")].find((el) => el.querySelector(".tk-kpi-label").textContent === label);
  return tile.querySelector("strong").textContent;
};

describe("Tickets page", () => {
  it("asks the server for the ticket list once when it loads", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Refund please");
    await new Promise((r) => setTimeout(r, 50));
    expect(api.tickets).toHaveBeenCalledTimes(1);
  });

  it("lists tickets with their labels", async () => {
    render(<Tickets user={LEAD} />);
    expect(await screen.findByText("Refund please")).toBeTruthy();
    expect(screen.getByText("Login broken")).toBeTruthy();
    expect(screen.getByText("High")).toBeTruthy();
    expect(within(screen.getByRole("table")).getByText("Account")).toBeTruthy();   // the Category filter also lists it
    expect(screen.queryByText("Negative")).toBeNull();   // sentiment is no longer shown on any screen
    expect(screen.getByText("Analysed")).toBeTruthy();
    expect(screen.getByText(/#2 ·/)).toBeTruthy();
  });

  it("shows the summary numbers, counting only what is still open", async () => {
    api.tickets.mockResolvedValue([T1, T2, T3, T4]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Refund please");
    expect(stat("Open tickets")).toBe("3");              // T4 is resolved
    expect(stat("High priority")).toBe("1");             // T4 is urgent but resolved, so it is not counted
    expect(stat("Needs analysis")).toBe("1");
    expect(stat("Drafts awaiting approval")).toBe("1");
  });

  it("filters with the chips and the search box, and says when nothing matches", async () => {
    api.tickets.mockResolvedValue([T1, T2, T3, T4]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Refund please");
    const chip = (name) => screen.getByRole("button", { name });
    fireEvent.click(chip("High priority"));
    expect(screen.getByText("Login broken")).toBeTruthy();
    expect(screen.queryByText("Old thing")).toBeNull();
    expect(chip("High priority").getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(chip("Draft ready"));
    expect(screen.getByText("Invoice question")).toBeTruthy();
    expect(screen.queryByText("Login broken")).toBeNull();
    fireEvent.click(chip("Resolved"));
    expect(screen.getByText("Old thing")).toBeTruthy();
    fireEvent.click(chip("All"));
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "BOB@X" } });
    expect(screen.getByText("Login broken")).toBeTruthy();
    expect(screen.queryByText("Refund please")).toBeNull();
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "zzz" } });
    expect(screen.getByText("No tickets match.")).toBeTruthy();
  });

  it("searches the ticket text as well as the subject", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Refund please");
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "sign in" } });
    expect(screen.getByText("Login broken")).toBeTruthy();
    expect(screen.queryByText("Refund please")).toBeNull();
  });

  describe("batch triage", () => {
    const confirmWith = (answer) => vi.spyOn(window, "confirm").mockReturnValue(answer);
    const T = (id, status) => ({ ...T1, id, status, subject: `Ticket ${id}` });

    it("counts the tickets still new and is disabled when there are none", async () => {
      api.tickets.mockResolvedValue([T(1, "new"), T(2, "new"), T(3, "triaged")]);
      const { unmount } = render(<Tickets user={LEAD} />);
      expect(await screen.findByText("Analyse all new tickets (2)")).toBeTruthy();
      unmount();
      api.tickets.mockResolvedValue([T(3, "triaged")]);
      render(<Tickets user={LEAD} />);
      const button = await screen.findByText("Analyse all new tickets (0)");
      expect(button.disabled).toBe(true);
    });

    it("asks for confirmation with the number of tickets and the cost warning, and does nothing if declined", async () => {
      const ask = confirmWith(false);
      api.tickets.mockResolvedValue([T(1, "new"), T(2, "new")]);
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("Analyse all new tickets (2)"));
      expect(ask.mock.calls[0][0]).toMatch(/Analyse 2 new tickets with AI\?/);
      expect(ask.mock.calls[0][0]).toMatch(/one batch at half price/);
      expect(api.startBacklog).not.toHaveBeenCalled();
    });

    it("says the first 200 when there are more, and uses the singular for one ticket", async () => {
      const ask = confirmWith(false);
      api.tickets.mockResolvedValue(Array.from({ length: 250 }, (_, i) => T(i + 1, "new")));
      const { unmount } = render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("Analyse all new tickets (250)"));
      expect(ask.mock.calls[0][0]).toMatch(/Analyse 200 new tickets with AI \(the first 200; run it again for the rest\)\?/);
      unmount();
      api.tickets.mockResolvedValue([T(1, "new")]);
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("Analyse all new tickets (1)"));
      expect(ask.mock.calls[1][0]).toMatch(/Analyse 1 new ticket with AI\?/);
    });

    it("starts the job when confirmed and shows live progress, then the result", async () => {
      confirmWith(true);
      api.tickets.mockResolvedValue([T(1, "new"), T(2, "new")]);
      api.startBacklog.mockImplementation(async () => {
        api.backlogStatus.mockResolvedValue(job({ running: true, total: 2, processed: 1 }));
        return job({ running: true, total: 2 });
      });
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("Analyse all new tickets (2)"));
      const busy = await screen.findByText("AI is analysing: 1 of 2 ready…");
      expect(busy.disabled).toBe(true);
      api.backlogStatus.mockResolvedValue(job({ total: 2, done: 2, finished_at: "2026-01-01T00:01:00" }));
      expect(await screen.findByText("Batch analysis finished: 2 analysed.", {}, { timeout: 5000 })).toBeTruthy();
    }, 10000);

    it("reports failures and why the job stopped early", async () => {
      confirmWith(true);
      api.tickets.mockResolvedValue([T(1, "new")]);
      api.startBacklog.mockImplementation(async () => {
        api.backlogStatus.mockResolvedValue(job({ running: true, total: 5 }));
        return job({ running: true });
      });
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("Analyse all new tickets (1)"));
      await screen.findByText("AI is analysing: 0 of 5 ready…");
      api.backlogStatus.mockResolvedValue(job({ done: 1, failed: 1, skipped: 1, stopped_reason: "Claude is not configured.", finished_at: "x" }));
      expect(await screen.findByText(/1 analysed, 1 failed, 1 already done\. Stopped early: Claude is not configured\./, {}, { timeout: 5000 })).toBeTruthy();
    }, 10000);

    it("shows the reason when the job cannot be started, for example one is already running", async () => {
      confirmWith(true);
      api.tickets.mockResolvedValue([T(1, "new")]);
      api.startBacklog.mockRejectedValue(new Error("A batch analysis is already running."));
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("Analyse all new tickets (1)"));
      expect(await screen.findByText("A batch analysis is already running.")).toBeTruthy();
    });

    it("picks up a job that is already running when the page loads, without announcing an old result", async () => {
      api.tickets.mockResolvedValue([T(1, "new")]);
      api.backlogStatus.mockResolvedValue(job({ running: true, total: 3, processed: 1 }));
      const { unmount } = render(<Tickets user={LEAD} />);
      expect(await screen.findByText("AI is analysing: 1 of 3 ready…")).toBeTruthy();
      unmount();
      api.backlogStatus.mockResolvedValue(job({ done: 3, finished_at: "x" }));   // finished long ago
      render(<Tickets user={LEAD} />);
      await screen.findByText("Analyse all new tickets (1)");
      expect(screen.queryByText(/Batch triage finished/)).toBeNull();
    });

    it("refreshes the ticket list more often while a job runs", async () => {
      api.tickets.mockResolvedValue([T(1, "new")]);
      api.backlogStatus.mockResolvedValue(job({ running: true, total: 3 }));
      render(<Tickets user={LEAD} />);
      await screen.findByText("AI is analysing: 0 of 3 ready…");
      const before = api.tickets.mock.calls.length;
      await waitFor(() => expect(api.tickets.mock.calls.length).toBeGreaterThan(before), { timeout: 5000 });
    }, 10000);
  });

  it("opens the ticket another page asked for, and tells the caller it did", async () => {
    // Used when Ask Docs sends you to the ticket you just added a draft to.
    const onOpened = vi.fn();
    api.ticket.mockResolvedValue(detail([PENDING]));
    render(<Tickets user={LEAD} openId={1} onOpened={onOpened} />);
    expect(await screen.findByText("Conversation")).toBeTruthy();
    expect(api.ticket).toHaveBeenCalledWith(1);
    expect(onOpened).toHaveBeenCalledTimes(1);
  });

  it("shows an empty state and server errors", async () => {
    api.tickets.mockResolvedValueOnce([]);
    const { unmount } = render(<Tickets user={LEAD} />);
    expect(await screen.findByText(/No tickets yet/)).toBeTruthy();
    unmount();
    api.tickets.mockRejectedValue(new Error("The database is unavailable."));
    render(<Tickets user={LEAD} />);
    expect(await screen.findByText("The database is unavailable.")).toBeTruthy();
  });

  it("loads the whole list once and filters in the page", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Refund please");
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "login" } });
    expect(api.tickets).toHaveBeenCalledTimes(1);
    expect(api.tickets).toHaveBeenCalledWith();
  });

  it("opens a ticket and shows the pending draft in an editable box", async () => {
    render(<Tickets user={LEAD} />);
    await open();
    expect(api.ticket).toHaveBeenCalledWith(1);
    expect(screen.getByText("I want my money back")).toBeTruthy();
    expect(screen.getByDisplayValue("Hello Ann")).toBeTruthy();
    expect(screen.getByText("Draft reply by AI · awaiting your approval")).toBeTruthy();
  });

  it("shows the triage result and the guardrails next to the ticket", async () => {
    api.ticket.mockResolvedValue({ ...detail([]), category: "billing", priority: "urgent", sentiment: "negative", status: "triaged" });
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByText("AI analysis").parentElement.textContent).toMatch(/Category.*Billing.*Priority.*Urgent/);
    expect(screen.queryByText("Sentiment")).toBeNull();
    expect(screen.getByText(/emails, phone numbers and card numbers are masked before text reaches the AI/)).toBeTruthy();
    expect(screen.getByText(/No drafts yet/)).toBeTruthy();
  });

  it("shows the AI summary under the triage result, and nothing when there is none", async () => {
    api.ticket.mockResolvedValue({ ...detail([]), category: "billing", priority: "high", sentiment: "negative", status: "triaged", summary: "Charged twice for INV-20931." });
    const { unmount } = render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByText("Charged twice for INV-20931.")).toBeTruthy();
    unmount();
    api.ticket.mockResolvedValue({ ...detail([]), category: "billing", priority: "high", sentiment: "negative", status: "triaged", summary: null });
    render(<Tickets user={LEAD} />);
    await open();
    expect(document.querySelector(".summary")).toBeNull();
  });

  it("lists the agent's steps in order with what each one did", async () => {
    api.steps.mockResolvedValue([
      { id: 1, actor: "agent", action: "triage", detail: "{}", outcome: "billing · high · negative", created_at: "2026-01-01T00:00:00" },
      { id: 2, actor: "agent", action: "tool:search_docs", detail: '{"query": "refund duplicate"}', outcome: "1 document(s) found: Refund Policy", created_at: "2026-01-01T00:00:05" },
      { id: 3, actor: "agent", action: "tool:draft_reply", detail: "{}", outcome: "Saved as pending, waiting for a human", created_at: "2026-01-01T00:00:09" },
      { id: 4, actor: "Sam", action: "reply_approved", detail: "reply=5", outcome: null, created_at: "2026-01-01T00:01:00" },
    ]);
    render(<Tickets user={LEAD} />);
    await open();
    const steps = [...document.querySelectorAll(".steps li")].map((li) => li.textContent);
    expect(steps).toHaveLength(4);
    expect(steps[0]).toContain("Ticket analysed");
    expect(steps[0]).toContain("billing · high · negative");
    expect(steps[1]).toContain("Help articles searched");
    expect(steps[1]).toContain("“refund duplicate” → 1 document(s) found: Refund Policy");
    expect(steps[2]).toContain("Saved as pending, waiting for a human");
    expect(steps[3]).toContain("Approved");
    expect(steps[3]).toContain("by Sam");
  });

  it("explains an empty step list and copes with unknown actions and unreadable detail", async () => {
    const { unmount } = render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByText(/Nothing yet\. Analyse the ticket or draft/)).toBeTruthy();
    unmount();
    api.steps.mockResolvedValue([
      { id: 9, actor: "agent", action: "tool:new_thing", detail: "not json{", outcome: null, created_at: "2026-01-01T00:00:00" },
      { id: 10, actor: "agent", action: "security_flag", detail: "x", outcome: "Text looks like instructions to the AI: bypass_review", created_at: "2026-01-01T00:00:01" },
    ]);
    render(<Tickets user={LEAD} />);
    await open();
    const steps = [...document.querySelectorAll(".steps li")].map((li) => li.textContent);
    expect(steps[0]).toContain("new_thing");
    expect(steps[1]).toContain("Flagged");
  });

  it("says triage is running for a brand-new untriaged ticket, and stops saying so once it has failed", async () => {
    const fresh = new Date(Date.now() - 20_000).toISOString().replace("Z", "");
    api.ticket.mockResolvedValue({ ...detail([]), created_at: fresh });
    const { unmount } = render(<Tickets user={LEAD} />);
    await open();
    expect(await screen.findByText("Analysis is running automatically…")).toBeTruthy();
    unmount();
    api.steps.mockResolvedValue([{ id: 1, actor: "agent", action: "auto_triage_failed", detail: "x", outcome: "Claude is not configured: set ANTHROPIC_API_KEY", created_at: fresh }]);
    render(<Tickets user={LEAD} />);
    await open();
    await waitFor(() => expect(screen.queryByText("Analysis is running automatically…")).toBeNull());
    expect(screen.getByText(/Automatic analysis failed/)).toBeTruthy();
    expect(screen.getByText(/Claude is not configured.*Press Analyse ticket to try again\./)).toBeTruthy();
  });

  it("shows who a ticket was assigned to and why, and when it needs a lead or AI analysis is off", async () => {
    const at = new Date(Date.now() - 20_000).toISOString().replace("Z", "");
    const step = (id, action, outcome) => ({ id, actor: "agent", action, detail: "x", outcome, created_at: at });
    api.steps.mockResolvedValue([step(1, "ticket_assigned", "Anita Rao (claude): Billing is Anita's main area. · 4s after the ticket was created"),
      step(2, "needs_lead", "no specialist for shipping has free capacity")]);
    const { unmount } = render(<Tickets user={LEAD} />);
    await open();
    expect(await screen.findByText(/Anita Rao \(AI\): Billing is Anita's main area/)).toBeTruthy();   // old audit rows say (claude); the page says (AI)
    expect(screen.getAllByText("Needs a lead")).toHaveLength(2);   // the step and the Assignment card
    expect(screen.getByText("no specialist for shipping has free capacity")).toBeTruthy();
    unmount();
    api.steps.mockResolvedValue([step(3, "needs_lead", "AI analysis not configured")]);
    render(<Tickets user={LEAD} />);
    await open();
    expect(await screen.findByText("AI analysis is off (no API key).")).toBeTruthy();
    expect(screen.queryByText("Analysis is running automatically…")).toBeNull();
  });

  it("does not claim triage is running when automatic triage is off, or the ticket is old or already triaged", async () => {
    const fresh = new Date(Date.now() - 20_000).toISOString().replace("Z", "");
    api.health.mockResolvedValue({ auto_triage: false });
    api.ticket.mockResolvedValue({ ...detail([]), created_at: fresh });
    const { unmount } = render(<Tickets user={LEAD} />);
    await open();
    expect(await screen.findByText(/Automatic analysis is off/)).toBeTruthy();
    unmount();
    api.health.mockResolvedValue({ auto_triage: true });
    api.ticket.mockResolvedValue(detail([]));   // created in 2026-01: long ago
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.queryByText("Analysis is running automatically…")).toBeNull();
    expect(screen.getByText("Not analysed yet. Press “Analyse ticket” to classify it.")).toBeTruthy();
  });

  it("refreshes the steps after triage", async () => {
    api.triage.mockResolvedValue({ category: "billing" });
    render(<Tickets user={LEAD} />);
    await open();
    const before = api.steps.mock.calls.length;
    fireEvent.click(screen.getByText("Analyse ticket"));
    await waitFor(() => expect(api.steps.mock.calls.length).toBeGreaterThan(before));
  });

  it("says so when a ticket has not been triaged and goes back to the list", async () => {
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByText(/Not analysed yet/)).toBeTruthy();
    fireEvent.click(screen.getByText("← All tickets"));
    expect(await screen.findByLabelText("Search tickets")).toBeTruthy();
    expect(screen.queryByText("Conversation")).toBeNull();
  });

  it("shows a load error on the detail page with a way back", async () => {
    api.ticket.mockRejectedValue(new Error("Ticket not found"));
    render(<Tickets user={LEAD} />);
    fireEvent.click(await screen.findByText("Refund please"));
    expect(await screen.findByText("Ticket not found")).toBeTruthy();
    expect(screen.getByText("← All tickets")).toBeTruthy();
  });

  it("warns the reviewer when a ticket looks like it is instructing the AI", async () => {
    api.ticket.mockResolvedValue({ ...detail([PENDING]), security_flags: ["tells the AI to ignore its instructions"] });
    render(<Tickets user={LEAD} />);
    await open();
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("may be trying to instruct the AI");
    expect(alert.textContent).toContain("it tells the AI to ignore its instructions");
    expect(alert.textContent).toContain("Read any draft carefully");
  });

  it("joins several warnings and shows none for an ordinary ticket", async () => {
    api.ticket.mockResolvedValue({ ...detail([PENDING]), security_flags: ["tells the AI to ignore its instructions", "asks the AI to reveal its prompt or instructions"] });
    const { unmount } = render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByRole("alert").textContent).toContain("ignore its instructions; it asks the AI to reveal");
    unmount();
    api.ticket.mockResolvedValue({ ...detail([PENDING]), security_flags: [] });
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("still works against a backend that sends no security_flags field", async () => {
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByDisplayValue("Hello Ann")).toBeTruthy();
  });

  it("offers approve, reject and regenerate without asking for a name: the signed-in user is the actor", async () => {
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByText("Approve & send").disabled).toBe(false);
    expect(screen.getByText("Reject").disabled).toBe(false);
    expect(screen.getByText("Regenerate").disabled).toBe(false);
    expect(screen.queryByText(/reviewer name/)).toBeNull();
  });

  it("approves and sends the human's edit", async () => {
    api.approve.mockResolvedValue({ status: "sent" });
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.change(screen.getByDisplayValue("Hello Ann"), { target: { value: "Hello Ann, refund approved" } });
    fireEvent.click(screen.getByText("Approve & send"));
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(5, "Hello Ann, refund approved"));
  });

  it("sends null when the draft was not edited", async () => {
    api.approve.mockResolvedValue({ status: "sent" });
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Approve & send"));
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(5, null));
  });

  it("rejects the draft", async () => {
    api.reject.mockResolvedValue({ status: "rejected" });
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Reject"));
    await waitFor(() => expect(api.reject).toHaveBeenCalledWith(5));
  });

  it("regenerates and reloads the ticket", async () => {
    api.regenerate.mockResolvedValue({ reply_id: 6, rejected_reply_id: 5 });
    render(<Tickets user={LEAD} />);
    await open();
    const loads = api.ticket.mock.calls.length;
    fireEvent.click(screen.getByText("Regenerate"));
    await waitFor(() => expect(api.regenerate).toHaveBeenCalledWith(5));
    await waitFor(() => expect(api.ticket.mock.calls.length).toBeGreaterThan(loads));
  });

  it("shows Drafting… and disables the buttons while a new draft is written", async () => {
    let finish;
    api.regenerate.mockReturnValue(new Promise((res) => { finish = res; }));
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Regenerate"));
    const busy = await screen.findByText("Drafting…");
    expect(busy.disabled).toBe(true);
    expect(screen.getByText("Approve & send").disabled).toBe(true);
    expect(screen.getByText("Reject").disabled).toBe(true);
    finish({ reply_id: 6 });
    await waitFor(() => expect(screen.getByText("Regenerate").disabled).toBe(false));
  });

  it("asks before discarding the reviewer's own edits, and does nothing if declined", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.change(screen.getByDisplayValue("Hello Ann"), { target: { value: "My own wording" } });
    fireEvent.click(screen.getByText("Regenerate"));
    expect(ask.mock.calls[0][0]).toMatch(/Discard your edits/);
    expect(api.regenerate).not.toHaveBeenCalled();
    ask.mockReturnValue(true);
    fireEvent.click(screen.getByText("Regenerate"));
    await waitFor(() => expect(api.regenerate).toHaveBeenCalledWith(5));
  });

  it("does not ask when the draft was not edited", async () => {
    const ask = vi.spyOn(window, "confirm");
    api.regenerate.mockResolvedValue({ reply_id: 6 });
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Regenerate"));
    await waitFor(() => expect(api.regenerate).toHaveBeenCalled());
    expect(ask).not.toHaveBeenCalled();
  });

  it("shows the server's reason when regenerating fails and keeps the draft", async () => {
    api.regenerate.mockRejectedValue(new Error("Claude's answer was cut off before it finished. Try again."));
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Regenerate"));
    expect(await screen.findByText(/cut off before it finished/)).toBeTruthy();
    expect(screen.getByDisplayValue("Hello Ann")).toBeTruthy();
  });

  describe("editing a ticket", () => {
    const startEdit = async (replies = []) => {
      api.ticket.mockResolvedValue(detail(replies));
      render(<Tickets user={LEAD} />);
      await open();
      fireEvent.click(screen.getByText("Edit ticket"));
      await screen.findByText("Save changes");
    };

    it("opens a form filled with the ticket and closes it on Cancel without saving", async () => {
      await startEdit();
      expect(screen.getByLabelText("Subject").value).toBe("Refund please");
      expect(screen.getByLabelText("Message").value).toBe("I want my money back");
      expect(screen.getByLabelText("Status").value).toBe("new");
      fireEvent.click(screen.getByText("Cancel"));
      expect(screen.queryByText("Save changes")).toBeNull();
      expect(api.updateTicket).not.toHaveBeenCalled();
    });

    it("sends only the fields that changed, then reloads and closes", async () => {
      api.updateTicket.mockResolvedValue({});
      await startEdit();
      const loads = api.ticket.mock.calls.length;
      fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "Refund for order 9" } });
      fireEvent.change(screen.getByLabelText("Priority"), { target: { value: "high" } });
      fireEvent.change(screen.getByLabelText("Status"), { target: { value: "resolved" } });
      fireEvent.click(screen.getByText("Save changes"));
      await waitFor(() => expect(api.updateTicket).toHaveBeenCalledWith(1, { subject: "Refund for order 9", status: "resolved", priority: "high" }));
      await waitFor(() => expect(screen.queryByText("Save changes")).toBeNull());
      expect(api.ticket.mock.calls.length).toBeGreaterThan(loads);
    });

    it("overrides the category from the list", async () => {
      api.ticket.mockResolvedValue({ ...detail([]), category: "billing", priority: "low", status: "triaged" });
      api.updateTicket.mockResolvedValue({});
      render(<Tickets user={LEAD} />);
      await open();
      fireEvent.click(screen.getByText("Edit ticket"));
      fireEvent.change(await screen.findByLabelText("Category"), { target: { value: "technical" } });
      fireEvent.click(screen.getByText("Save changes"));
      await waitFor(() => expect(api.updateTicket).toHaveBeenCalledWith(1, { category: "technical" }));
    });

    it("does not call the server when nothing was changed", async () => {
      await startEdit();
      fireEvent.click(screen.getByText("Save changes"));
      await waitFor(() => expect(screen.queryByText("Save changes")).toBeNull());
      expect(api.updateTicket).not.toHaveBeenCalled();
    });

    it("blocks saving an empty subject or message", async () => {
      await startEdit();
      fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "   " } });
      expect(screen.getByText("Save changes").disabled).toBe(true);
      fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "ok" } });
      fireEvent.change(screen.getByLabelText("Message"), { target: { value: "" } });
      expect(screen.getByText("Save changes").disabled).toBe(true);
    });

    it("locks the status while a draft is pending and says why", async () => {
      await startEdit([PENDING]);
      expect(screen.getByLabelText("Status").disabled).toBe(true);
      expect(screen.getByText(/Approve or reject the pending draft before changing the status/)).toBeTruthy();
      expect(screen.getByLabelText("Subject").disabled).toBe(false);
    });

    it("never offers Draft ready as a choice to set by hand", async () => {
      api.ticket.mockResolvedValue({ ...detail([]), status: "drafted" });
      render(<Tickets user={LEAD} />);
      await open();
      fireEvent.click(screen.getByText("Edit ticket"));
      const options = [...(await screen.findByLabelText("Status")).querySelectorAll("option")];
      expect(options.map((o) => o.textContent)).toEqual(["Draft ready", "New", "Analysed", "Resolved"]);
      expect(options[0].disabled).toBe(true);
    });

    it("shows the server's reason and keeps the form and the typed text when saving fails", async () => {
      api.updateTicket.mockRejectedValue(new Error("Approve or reject the pending draft before changing the status."));
      await startEdit();
      fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "My new subject" } });
      fireEvent.click(screen.getByText("Save changes"));
      expect(await screen.findByRole("alert")).toBeTruthy();
      expect(screen.getByText(/before changing the status/)).toBeTruthy();
      expect(screen.getByLabelText("Subject").value).toBe("My new subject");
      expect(screen.getByText("Save changes").disabled).toBe(false);
    });

    it("shows a triage retry in the agent steps", async () => {
      api.steps.mockResolvedValue([
        { id: 1, actor: "agent", action: "triage_retry", detail: "ticket=1", outcome: "The first answer was not a valid classification, so Claude was asked again.", created_at: "2026-01-01T00:00:00" },
      ]);
      api.ticket.mockResolvedValue(detail([]));
      render(<Tickets user={LEAD} />);
      await open();
      expect(await screen.findByText("Analysis retried")).toBeTruthy();
      expect(screen.getByText(/so Claude was asked again/)).toBeTruthy();
    });

    it("shows the reviewer agent's step in plain words", async () => {
      const step = (id, action, outcome) => ({ id, actor: "reviewer", action, detail: "{}", outcome, created_at: "2026-01-01T00:00:00" });
      api.steps.mockResolvedValue([
        step(1, "reviewer_approved", "Reviewer agent: approved – the answer matches the warranty document"),
        step(2, "reviewer_held", "Reviewer agent: held – reply mentions a refund. Sent to Anita with the draft."),
      ]);
      api.ticket.mockResolvedValue(detail([]));
      render(<Tickets user={LEAD} />);
      await open();
      expect(await screen.findByText("Reviewer agent: approved – the answer matches the warranty document")).toBeTruthy();
      expect(screen.getByText("Reviewer agent: held – reply mentions a refund. Sent to Anita with the draft.")).toBeTruthy();
      expect(screen.queryByText(/reviewer_held|Claude/)).toBeNull();
    });

    it("shows the history tools in the agent steps with what they found", async () => {
      // The reviewer can see that the agent looked at the customer's earlier tickets, and which one it read.
      const step = (id, action, detail, outcome) => ({ id, actor: "agent", action, detail, outcome, created_at: "2026-01-01T00:00:00" });
      api.steps.mockResolvedValue([
        step(1, "tool:get_customer_history", "{}", "2 earlier ticket(s) found"),
        step(2, "tool:get_ticket", '{"ticket_id": 4}', "Read earlier ticket #4"),
      ]);
      api.ticket.mockResolvedValue(detail([]));
      render(<Tickets user={LEAD} />);
      await open();
      expect(await screen.findByText("Customer history checked")).toBeTruthy();
      expect(screen.getByText("2 earlier ticket(s) found")).toBeTruthy();
      expect(screen.getByText("Earlier ticket read")).toBeTruthy();
      expect(screen.getByText("Read earlier ticket #4")).toBeTruthy();
    });

    it("shows a draft added from Ask Docs in the agent steps", async () => {
      api.steps.mockResolvedValue([{ id: 1, actor: "Sam", action: "reply_from_docs", detail: "ticket=1 reply=5 docs=7", outcome: "Draft added from an Ask Docs answer; it still needs approval.", created_at: "2026-01-01T00:00:00" }]);
      api.ticket.mockResolvedValue(detail([]));
      render(<Tickets user={LEAD} />);
      await open();
      expect(await screen.findByText("Draft added from Ask Docs")).toBeTruthy();
    });

    it("shows the edit in the agent steps", async () => {
      api.steps.mockResolvedValue([{ id: 1, actor: "Sam", action: "ticket_edited", detail: "ticket=1 fields=priority", outcome: "priority: low → high", created_at: "2026-01-01T00:00:00" }]);
      api.ticket.mockResolvedValue(detail([]));
      render(<Tickets user={LEAD} />);
      await open();
      expect(await screen.findByText(/by Sam: priority: low → high/)).toBeTruthy();
    });
  });

  it("shows an API failure from approve without losing the draft", async () => {
    api.approve.mockRejectedValue(new Error("delivery failed: smtp down"));
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Approve & send"));
    expect(await screen.findByText("delivery failed: smtp down")).toBeTruthy();
    expect(screen.getByDisplayValue("Hello Ann")).toBeTruthy();
  });

  it("shows decided replies read-only with the person who sent them", async () => {
    api.ticket.mockResolvedValue(detail([{ id: 6, status: "sent", draft: "Sent text", reviewer: "Pat" }]));
    render(<Tickets user={LEAD} />);
    await open();
    expect(screen.getByText("Sent text")).toBeTruthy();
    expect(screen.getByText(/Pat · approved and sent/)).toBeTruthy();
    expect(screen.queryByText("Approve & send")).toBeNull();
  });

  it("runs triage and draft, with the buttons disabled while busy", async () => {
    let finish;
    api.triage.mockReturnValue(new Promise((r) => { finish = r; }));
    api.draft.mockResolvedValue({ reply_id: 9 });
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Analyse ticket"));
    expect((await screen.findByText("Analysing…")).disabled).toBe(true);
    expect(screen.getByText("Draft reply").disabled).toBe(true);
    finish({ category: "billing" });
    await waitFor(() => expect(screen.getByText("Analyse ticket").disabled).toBe(false));
    fireEvent.click(screen.getByText("Draft reply"));
    await waitFor(() => expect(api.draft).toHaveBeenCalledWith(1));
  });

  it("shows Claude errors from triage", async () => {
    api.triage.mockRejectedValue(new Error("Claude is not configured: set ANTHROPIC_API_KEY"));
    render(<Tickets user={LEAD} />);
    await open();
    fireEvent.click(screen.getByText("Analyse ticket"));
    expect(await screen.findByText(/Claude is not configured/)).toBeTruthy();
  });

  it("creates a ticket from the form and opens it", async () => {
    api.createTicket.mockResolvedValue({ id: 1 });
    render(<Tickets user={LEAD} />);
    fireEvent.click(await screen.findByText("+ New ticket"));
    fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "new@x.com" } });
    fireEvent.change(screen.getByPlaceholderText("Subject"), { target: { value: "Help" } });
    fireEvent.change(screen.getByPlaceholderText("Describe the issue"), { target: { value: "It broke" } });
    fireEvent.click(screen.getByText("Create"));
    await waitFor(() => expect(api.createTicket).toHaveBeenCalledWith(
      { customer_email: "new@x.com", subject: "Help", body: "It broke" }, { defer: false }));
    await waitFor(() => expect(api.ticket).toHaveBeenCalledWith(1));
  });

  describe("customer account on the new ticket form", () => {
    const BEA = { id: 7, display_name: "Bea Portal", email: "bea@x.com" };
    const NOTE = "This ticket and approved replies will be visible to Bea Portal in their customer portal.";

    it("offers the accounts, hides the email box for one, shows who will see the ticket and sends the account id", async () => {
      api.customers.mockResolvedValue([BEA]);
      api.createTicket.mockResolvedValue({ id: 1 });
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("+ New ticket"));
      expect(screen.queryByText(NOTE)).toBeNull();
      fireEvent.change(await screen.findByLabelText("Customer account"), { target: { value: "7" } });
      expect(screen.getByText(NOTE)).toBeTruthy();
      expect(screen.queryByPlaceholderText("Customer email")).toBeNull();
      fireEvent.change(screen.getByPlaceholderText("Subject"), { target: { value: "Help" } });
      fireEvent.change(screen.getByPlaceholderText("Describe the issue"), { target: { value: "It broke" } });
      fireEvent.click(screen.getByText("Create"));
      await waitFor(() => expect(api.createTicket).toHaveBeenCalledWith({ customer_user_id: 7, subject: "Help", body: "It broke" }, { defer: false }));
    });

    it("shows the same note when the typed email matches an account (any case), and not for another address", async () => {
      api.customers.mockResolvedValue([BEA]);
      render(<Tickets user={LEAD} />);
      fireEvent.click(await screen.findByText("+ New ticket"));
      await screen.findByLabelText("Customer account");
      fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "BEA@x.com" } });
      expect(screen.getByText(NOTE)).toBeTruthy();
      fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "other@x.com" } });
      expect(screen.queryByText(NOTE)).toBeNull();
    });
  });

  it("keeps the form open and shows the message when creation fails", async () => {
    api.createTicket.mockRejectedValue(new Error("customer_email: String should match pattern"));
    render(<Tickets user={LEAD} />);
    fireEvent.click(await screen.findByText("+ New ticket"));
    fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "bad@x.co" } });
    fireEvent.change(screen.getByPlaceholderText("Subject"), { target: { value: "s" } });
    fireEvent.change(screen.getByPlaceholderText("Describe the issue"), { target: { value: "b" } });
    fireEvent.click(screen.getByText("Create"));
    expect(await screen.findByText(/String should match pattern/)).toBeTruthy();
    expect(screen.getByPlaceholderText("Subject").value).toBe("s");
  });
});

describe("slow list answers", () => {
  it("does not ask for the list again on a timer tick while the first request is still running", async () => {
    vi.useFakeTimers();
    let release;
    api.tickets.mockImplementation(() => new Promise((res) => { release = () => res([T1]); }));
    render(<Tickets user={LEAD} />);
    await vi.advanceTimersByTimeAsync(25000);
    expect(api.tickets).toHaveBeenCalledTimes(1);
    release();
    await vi.advanceTimersByTimeAsync(10000);
    expect(api.tickets.mock.calls.length).toBeGreaterThanOrEqual(2);
    vi.useRealTimers();
  });
});
