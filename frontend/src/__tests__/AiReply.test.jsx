import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import { blockedWords, clock } from "../pages/AiReplyCard.jsx";
import Tickets from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: { health: vi.fn(), backlogStatus: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), customers: vi.fn(), team: vi.fn(), cancelAutoReply: vi.fn(), editAutoReply: vi.fn() },
}));

const LEAD = { id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" };
const ANITA = { id: 1, username: "anita.ops", display_name: "Anita Rao", role: "ops_specialist" };
const CHECKS = JSON.stringify([
  { key: "intent", passed: true, text: "Read as a plain question" }, { key: "priority", passed: true, text: "Priority is not high" },
  { key: "reply", passed: true, text: "The reply is built from the documents and passed its checks" }]);
const SOURCES = JSON.stringify([{ id: 11, title: "Lumo Help: Supported languages for live translation" }]);
const base = { customer_email: "c@x.com", created_at: "2026-01-01T00:00:00", priority: "low", sentiment: "neutral", body: "Which languages?", category: "technical", summary: "Asks about languages",
  assigned_to: 1, assignee_name: "Anita Rao", assignment_source: "claude", can_decide: true, can_reassign: false, attachments: [], security_flags: [],
  auto_reply_state: null, auto_reply_reason: null, auto_reply_checks: null, auto_reply_sources: null, auto_reply_text: null, auto_reply_confidence: null, auto_reply_seconds_left: null };
const T = (id, over) => ({ ...base, id, subject: `Ticket ${id}`, status: "triaged", replies: [], ...over });
const HELD = T(7, { auto_reply_state: "held", auto_reply_checks: CHECKS, auto_reply_sources: SOURCES, auto_reply_confidence: 0.93, auto_reply_text: "Live translation supports English and Spanish.", auto_reply_seconds_left: 272,
  replies: [{ id: 70, status: "held", source: "ai", draft: "Live translation supports English and Spanish.", send_after: "2026-01-01T00:05:00", decided_at: null }] });
const SENT = T(8, { status: "resolved", auto_reply_state: "sent", auto_reply_checks: CHECKS, auto_reply_sources: SOURCES, auto_reply_confidence: 0.93,
  replies: [{ id: 80, status: "sent", source: "ai", draft: "Live translation supports English, Spanish, Japanese, French and Hindi.", decided_at: "2026-01-01T00:06:00" }] });

beforeEach(() => {
  vi.clearAllMocks();
  api.tickets.mockResolvedValue([]);
  api.team.mockResolvedValue([]);
  api.customers.mockResolvedValue([]);
  api.health.mockResolvedValue({ auto_triage: true });
  api.backlogStatus.mockResolvedValue({ running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [] });
  api.steps.mockResolvedValue([]);
});
afterEach(() => vi.useRealTimers());

const open = async (t, user = ANITA) => {
  api.ticket.mockResolvedValue(t);
  render(<Tickets user={user} openId={t.id} />);
  await screen.findByText(`#${t.id} · Ticket ${t.id}`);
};
const rows = () => within(screen.getByRole("table")).getAllByRole("row").slice(1);

describe("the ticket list", () => {
  it("shows the status chip and, for a ticket the AI answered, an Answered by AI marker beside it", async () => {
    const WAITING = { ...SENT, id: 40, subject: "Ticket 40", status: "waiting_customer" };
    api.tickets.mockResolvedValue([SENT, WAITING, T(9, { status: "resolved" })]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 8");
    const [solved, waiting, human] = rows();
    expect(within(solved).getByText("Answered by AI").className).toContain("chip-ai");
    expect(within(solved).getByText("Resolved")).toBeTruthy();
    expect(within(waiting).getByText("Waiting on customer", { selector: ".tk-chip" }).className).toContain("chip-waiting");
    expect(within(waiting).getByText("Answered by AI")).toBeTruthy();
    expect(within(human).getByText("Resolved")).toBeTruthy();
    expect(within(human).queryByText("Answered by AI")).toBeNull();
  });

  it("filters to AI replied tickets only", async () => {
    api.tickets.mockResolvedValue([SENT, T(9, { status: "resolved" }), T(10, { auto_reply_state: "held" })]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 8");
    fireEvent.click(screen.getByRole("button", { name: "AI replied" }));
    expect(rows()).toHaveLength(1);
    expect(screen.getByText("Ticket 8")).toBeTruthy();
    expect(screen.queryByText("Ticket 9")).toBeNull();
  });

  it("does not count an AI reply that is only waiting, cancelled or reopened as answered", async () => {
    api.tickets.mockResolvedValue(["held", "cancelled", "reopened", "blocked"].map((s, i) => T(20 + i, { auto_reply_state: s })));
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 20");
    fireEvent.click(screen.getByRole("button", { name: "AI replied" }));
    expect(screen.queryByRole("table")).toBeNull();
  });
});

describe("the Customer action card", () => {
  it("lists what was offered and what the customer did, with no buttons", async () => {
    await open(T(41, { auto_reply_state: "sent", status: "waiting_customer",
      customer_actions: [{ id: 1, kind: "pause_plan", status: "proposed", highlight: "pause", proposed_at: "2026-01-01T00:00:00", decided_at: null, undo_until: null },
        { id: 2, kind: "cancel_plan", status: "confirmed", highlight: null, proposed_at: "2026-01-01T00:00:00", decided_at: "2026-01-01T00:05:00", undo_until: "2026-01-02T00:05:00" }] }));
    const card = screen.getByRole("region", { name: "Customer action" });
    expect(within(card).getByText(/Pause AI Pro: offered, waiting for the customer/)).toBeTruthy();
    expect(within(card).getByText(/Cancel AI Pro: confirmed by the customer/)).toBeTruthy();
    expect(within(card).queryByRole("button")).toBeNull();
    expect(within(card).getByText(/nobody on the team can confirm it for them/)).toBeTruthy();
  });

  it("names the order for an address change and never shows an address", async () => {
    await open(T(43, { auto_reply_state: "sent", status: "waiting_customer",
      customer_actions: [{ id: 3, kind: "change_address", status: "confirmed", highlight: null, order: "LUMO-20001", proposed_at: "2026-01-01T00:00:00", decided_at: "2026-01-01T00:05:00", undo_until: null }] }));
    const card = screen.getByRole("region", { name: "Customer action" });
    expect(within(card).getByText(/Change delivery address LUMO-20001: confirmed by the customer/)).toBeTruthy();
    expect(within(card).getByText(/never shown here/)).toBeTruthy();
  });

  it("names the invoice for a resend and has no buttons", async () => {
    await open(T(44, { auto_reply_state: "sent", status: "waiting_customer",
      customer_actions: [{ id: 4, kind: "resend_invoice", status: "confirmed", highlight: null, order: "INV-1001", proposed_at: "2026-01-01T00:00:00", decided_at: "2026-01-01T00:05:00", undo_until: null }] }));
    const card = screen.getByRole("region", { name: "Customer action" });
    expect(within(card).getByText(/Resend invoice INV-1001: confirmed by the customer/)).toBeTruthy();
    expect(within(card).queryByRole("button")).toBeNull();
  });

  it("is not shown when the ticket has no offers", async () => {
    await open(T(42, { customer_actions: [] }));
    expect(screen.queryByRole("region", { name: "Customer action" })).toBeNull();
  });
});

describe("order status lines on the card", () => {
  it("shows the order lookup and the order state as check lines", async () => {
    const checks = JSON.stringify([{ key: "order", passed: true, text: "Order looked up: LUMO-20791 · shipped" }, { key: "order_state", passed: true, text: "The order is shipped and on its way" }]);
    await open(T(31, { auto_reply_state: "held", auto_reply_checks: checks, auto_reply_text: "Your order has shipped.", auto_reply_seconds_left: 60,
      replies: [{ id: 91, status: "held", source: "ai", draft: "Your order has shipped.", send_after: "2026-01-01T00:05:00", decided_at: null }] }));
    expect(screen.getByText("Order looked up: LUMO-20791 · shipped")).toBeTruthy();
    expect(screen.getByText("The order is shipped and on its way")).toBeTruthy();
  });

  it("explains a blocked order in words", async () => {
    const checks = JSON.stringify([{ key: "order_state", passed: false, text: "Not sent automatically: the order is delayed, so a person handles it" }]);
    await open(T(32, { auto_reply_state: "blocked", auto_reply_reason: "Not sent automatically: the order is delayed, so a person handles it", auto_reply_checks: checks }));
    expect(screen.getAllByText(/the order is delayed, so a person handles it/).length).toBeGreaterThan(0);
  });
});

describe("the reopened card wording", () => {
  const REOPENED = (source) => T(30, { auto_reply_state: "reopened", replies: [{ id: 90, status: "sent", source, draft: "Hello", decided_at: "2026-01-01T00:06:00" }] });

  it("says the AI answered when the last sent reply was the AI's", async () => {
    await open(REOPENED("ai"));
    expect(screen.getByText(/The AI answered this ticket and the customer asked for more help/)).toBeTruthy();
  });

  it("says the customer asked for more help after our reply when a person sent the last reply", async () => {
    await open(REOPENED("ai_edited"));
    expect(screen.getByText("The customer asked for more help after our reply. A person now owns it.")).toBeTruthy();
    expect(screen.queryByText(/The AI answered this ticket/)).toBeNull();
  });
});

describe("the AI reply card", () => {
  it("shows a held reply with its text, sources, confidence, checks in words and a countdown", async () => {
    await open(HELD);
    const card = screen.getByRole("region", { name: "AI reply" });
    expect(within(card).getByText("AI reply waiting to be sent")).toBeTruthy();
    expect(within(card).getByText("4:32")).toBeTruthy();
    expect(within(card).getByText("Live translation supports English and Spanish.")).toBeTruthy();
    expect(within(card).getByText(/Sources: Lumo Help: Supported languages/)).toBeTruthy();
    expect(within(card).getByText(/93% sure/)).toBeTruthy();
    expect(within(card).getByRole("list", { name: "Checks" }).querySelectorAll("li.pass")).toHaveLength(3);
  });

  it("counts down every second", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open(HELD);
    expect(screen.getByText("4:32")).toBeTruthy();
    await act(async () => { vi.advanceTimersByTime(3000); });
    expect(screen.getByText("4:29")).toBeTruthy();
  });

  it("cancels the reply through the API and reloads", async () => {
    api.cancelAutoReply.mockResolvedValue({});
    await open(HELD);
    api.ticket.mockResolvedValue({ ...HELD, auto_reply_state: "cancelled", replies: [{ ...HELD.replies[0], status: "cancelled" }] });
    fireEvent.click(screen.getByRole("button", { name: "Cancel reply" }));
    await waitFor(() => expect(api.cancelAutoReply).toHaveBeenCalledWith(70));
    expect(await screen.findByText(/cancelled, so nothing was sent automatically/)).toBeTruthy();
  });

  it("edits the reply into a draft the person approves", async () => {
    api.editAutoReply.mockResolvedValue({});
    await open(HELD);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getByLabelText("Edit AI reply");
    expect(box.value).toBe("Live translation supports English and Spanish.");
    fireEvent.change(box, { target: { value: "A better answer." } });
    expect(screen.getByText(/not sent until you approve/)).toBeTruthy();
    api.ticket.mockResolvedValue(T(7, { status: "drafted", auto_reply_state: "edited", replies: [{ id: 70, status: "pending", source: "ai_edited", draft: "A better answer." }] }));
    fireEvent.click(screen.getByRole("button", { name: "Save as draft" }));
    await waitFor(() => expect(api.editAutoReply).toHaveBeenCalledWith(70, "A better answer."));
    expect(await screen.findByText(/edited and is now a normal draft/)).toBeTruthy();
    expect(await screen.findByLabelText("Draft reply")).toBeTruthy();
  });

  it("shows the server's reason when a cancel is refused", async () => {
    api.cancelAutoReply.mockRejectedValue(new Error("This reply is already being sent."));
    await open(HELD);
    fireEvent.click(screen.getByRole("button", { name: "Cancel reply" }));
    expect((await screen.findByRole("alert")).textContent).toBe("This reply is already being sent.");
  });

  it("disables Cancel and Edit for someone who is not the assignee or lead, and says who can", async () => {
    await open({ ...HELD, can_decide: false, assigned_to: 2, assignee_name: "Rahul Verma" });
    expect(screen.getByRole("button", { name: "Cancel reply" }).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Edit" }).disabled).toBe(true);
    expect(screen.getByText("Only Rahul Verma or the ops lead can cancel or edit this reply.")).toBeTruthy();
  });

  it("shows a sent reply as Answered by AI, with the chip in the title, and no buttons", async () => {
    await open(SENT);
    const card = screen.getByRole("region", { name: "AI reply" });
    expect(within(card).getByText("Answered by AI")).toBeTruthy();
    expect(within(card).getByText(/Sent automatically/)).toBeTruthy();
    expect(within(card).getByText(/Japanese, French and Hindi/)).toBeTruthy();
    expect(within(card).queryByRole("button", { name: "Cancel reply" })).toBeNull();
    expect(document.querySelector(".detail-title .chip-ai")).toBeTruthy();
    expect(screen.getAllByText(/Japanese, French and Hindi/)).toHaveLength(2);   // the AI reply card and the conversation
  });

  it("shows Not sent automatically with the reason for a blocked ticket, and the checks behind it", async () => {
    const failed = JSON.stringify([{ key: "category", passed: false, text: "Not sent automatically: billing or account tickets always go to a person" }]);
    await open(T(9, { auto_reply_state: "blocked", auto_reply_reason: "Not sent automatically: billing or account tickets always go to a person", auto_reply_checks: failed }));
    const card = screen.getByRole("region", { name: "AI reply" });
    expect(within(card).getByRole("status").textContent).toBe("Not sent automatically: billing or account tickets always go to a person");
    expect(within(card).getByRole("list", { name: "Checks" }).querySelector("li.fail")).toBeTruthy();
  });

  it("adds the prefix to a reason that lacks it, and shows nothing before a decision", async () => {
    expect(blockedWords("the daily cap is reached")).toBe("Not sent automatically: the daily cap is reached");
    expect(blockedWords("Not sent automatically: x")).toBe("Not sent automatically: x");
    await open(T(11, { auto_reply_state: null }));
    expect(screen.queryByRole("region", { name: "AI reply" })).toBeNull();
  });

  it("formats the countdown as m:ss and never below zero", () => {
    expect([clock(272), clock(59), clock(0), clock(-5), clock(600)]).toEqual(["4:32", "0:59", "0:00", "0:00", "10:00"]);
  });

  it("describes the AI reply steps in the ticket's step list in words", async () => {
    api.steps.mockResolvedValue([
      { id: 1, action: "auto_reply_held", outcome: "Held", created_at: "2026-01-01T00:00:00Z" },
      { id: 2, action: "auto_reply_sent", outcome: "Sent", created_at: "2026-01-01T00:05:00Z" },
      { id: 3, action: "ticket_reopened", outcome: "The customer asked for more help", created_at: "2026-01-01T00:06:00Z" }]);
    await open(SENT);
    for (const w of ["AI reply held before sending", "AI reply sent", "Customer asked for more help"]) expect(await screen.findByText(w)).toBeTruthy();
  });
});

describe("action steps in the ticket's step list", () => {
  it("shows plain words instead of the technical audit names", async () => {
    const names = ["order_lookup", "plan_lookup", "invoice_lookup", "plan_action_proposed", "plan_action_confirmed", "address_action_proposed", "address_action_confirmed",
      "invoice_action_proposed", "invoice_resent", "ticket_solved_by_action"];
    api.steps.mockResolvedValue(names.map((action, i) => ({ id: i + 1, action, outcome: "", created_at: "2026-01-01T00:00:00Z" })));
    await open(SENT);
    for (const w of ["Order looked up", "Plan looked up", "Invoice looked up", "Pause or cancel offered", "Plan change confirmed by the customer", "Address change offered",
      "Address changed by the customer", "Invoice copy offered", "Invoice copy sent to the customer", "Solved: the customer confirmed the change"]) {
      expect(await screen.findByText(w)).toBeTruthy();
    }
    for (const n of names) expect(screen.queryByText(n)).toBeNull();
  });
});

describe("auto-draft on the ticket page", () => {
  const PENDING = { id: 90, status: "pending", source: null, draft: "We are looking into the double charge." };

  it("says Drafted by AI, waiting for your approval on the automatic draft only", async () => {
    await open(T(30, { status: "drafted", auto_draft_state: "drafted", auto_draft_reply_id: 90, replies: [PENDING] }));
    expect(screen.getByText("Drafted by AI, waiting for your approval")).toBeTruthy();
    expect(screen.getByLabelText("Draft reply").value).toBe(PENDING.draft);
  });

  it("keeps the normal heading for a draft made by a click or a regenerated one", async () => {
    await open(T(31, { status: "drafted", auto_draft_state: "drafted", auto_draft_reply_id: 5, replies: [PENDING] }));
    expect(screen.queryByText("Drafted by AI, waiting for your approval")).toBeNull();
    expect(screen.getByText(/awaiting your approval/)).toBeTruthy();
  });

  it("shows why there is no automatic draft, and offers a retry when it failed", async () => {
    await open(T(32, { auto_draft_state: "skipped", auto_draft_reason: "No automatic draft: daily AI cost limit reached" }));
    expect(screen.getByText("No automatic draft: daily AI cost limit reached")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Draft reply" })).toBeTruthy();
  });

  it("adds Press Draft reply to try again for a failed automatic draft", async () => {
    await open(T(33, { auto_draft_state: "failed", auto_draft_reason: "No automatic draft: the AI could not write the draft (boom)" }));
    expect(screen.getByText(/could not write the draft \(boom\)\. Press Draft reply to try again\./)).toBeTruthy();
  });

  it("says nothing about auto-draft on a resolved ticket or when it was never considered", async () => {
    await open(T(34, { status: "resolved", auto_draft_state: "skipped", auto_draft_reason: "No automatic draft: the ticket is already resolved" }));
    expect(screen.queryByText(/No automatic draft/)).toBeNull();
  });

  it("describes the automatic draft steps in words", async () => {
    api.steps.mockResolvedValue([
      { id: 1, action: "auto_draft_created", outcome: "Drafted by AI, waiting for approval", actor: "system", created_at: "2026-01-01T00:00:00Z" },
      { id: 2, action: "auto_draft_skipped", outcome: "No automatic draft: auto-draft is switched off", actor: "system", created_at: "2026-01-01T00:00:00Z" },
      { id: 3, action: "auto_draft_failed", outcome: "No automatic draft: boom", actor: "system", created_at: "2026-01-01T00:00:00Z" }]);
    await open(T(35));
    for (const w of ["Drafted by AI", "No automatic draft", "Automatic draft failed"]) expect((await screen.findAllByText(w)).length).toBeGreaterThan(0);
  });
});
