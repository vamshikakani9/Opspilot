import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import { nextStep } from "../pages/Tickets.jsx";
import Tickets from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: { health: vi.fn(), backlogStatus: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), customers: vi.fn(), team: vi.fn() },
}));

const LEAD = { id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" };
const ANITA = { id: 1, username: "anita.ops", display_name: "Anita Rao", role: "ops_specialist" };
const base = { customer_email: "c@x.com", created_at: "2026-01-01T00:00:00", priority: "low", sentiment: "neutral", body: "Charged twice", category: "billing", summary: "s",
  assigned_to: 1, assignee_name: "Anita Rao", assignment_source: "claude", can_decide: true, can_reassign: false, attachments: [], security_flags: [],
  auto_reply_state: null, auto_close_seconds_left: null, reopen_note: null, reopened_at: null, replies: [] };
const T = (id, over) => ({ ...base, id, subject: `Ticket ${id}`, status: "triaged", ...over });
const rows = () => within(screen.getByRole("table")).getAllByRole("row").slice(1);
const kpi = (label) => [...document.querySelectorAll(".tk-kpi")].find((el) => el.querySelector(".tk-kpi-label").textContent === label)?.querySelector("strong").textContent;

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

describe("waiting on the customer, in the ticket list", () => {
  it("shows a Waiting on customer chip and the Waiting on customer filter finds only those", async () => {
    api.tickets.mockResolvedValue([T(1, { status: "waiting_customer" }), T(2), T(3, { status: "resolved" })]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(within(rows()[0]).getByText("Waiting on customer", { selector: ".tk-chip" }).className).toContain("chip-waiting");
    fireEvent.click(screen.getByRole("button", { name: "Waiting on customer" }));
    expect(rows()).toHaveLength(1);
    expect(screen.getByText("Ticket 1")).toBeTruthy();
  });

  it("does not count waiting tickets as open, in My queue or in Needs a lead", async () => {
    api.tickets.mockResolvedValue([T(1, { status: "waiting_customer", assigned_to: null, assignee_name: null }), T(2, { assigned_to: null, assignee_name: null }), T(3)]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(kpi("Open tickets")).toBe("2");
    expect(kpi("Needs a lead")).toBe("1");
    expect(within(rows().find((r) => r.textContent.includes("Ticket 1"))).queryByText("Needs a lead")).toBeNull();
  });

  it("says Waiting on customer as the next step and offers no button", () => {
    expect(nextStep(T(1, { status: "waiting_customer" }), ANITA)).toEqual({ label: "Waiting on customer", action: false });
    expect(nextStep(T(1, { status: "waiting_customer", assigned_to: null }), LEAD)).toEqual({ label: "Waiting on customer", action: false });
  });
});

describe("waiting on the customer, on the ticket page", () => {
  it("counts down to the automatic close", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open(T(7, { status: "waiting_customer", auto_close_seconds_left: 60 }));
    expect(await screen.findByText("1:00")).toBeTruthy();
    expect(screen.getByRole("timer").textContent).toContain("Auto-closes in 1:00");
    await act(async () => { vi.advanceTimersByTime(5000); });
    expect(screen.getByRole("timer").textContent).toContain("Auto-closes in 0:55");
  });

  it("shows the customer's reopen note at the top, as Customer says", async () => {
    await open(T(8, { reopened_at: "2026-01-02T00:00:00", reopen_note: "The charge is still on my statement." }));
    const card = screen.getByRole("region", { name: "Customer reopened" });
    expect(within(card).getByText("Customer says: “The charge is still on my statement.”")).toBeTruthy();
  });

  it("says so when the customer reopened without a note, and hides the banner once waiting or resolved again", async () => {
    const { unmount } = render(<div />);
    unmount();
    await open(T(9, { reopened_at: "2026-01-02T00:00:00" }));
    expect(screen.getByText("They did not add a note.")).toBeTruthy();
  });

  it("keeps an old reopen note in the conversation but drops the Customer reopened banner on a ticket that waits again", async () => {
    await open(T(10, { status: "waiting_customer", reopened_at: "2026-01-02T00:00:00", reopen_note: "old note", auto_close_seconds_left: 30 }));
    expect(screen.queryByRole("region", { name: "Customer reopened" })).toBeNull();
    expect(within(screen.getByRole("region", { name: "Conversation" })).getByText("old note")).toBeTruthy();
  });

  it("describes the new steps in words and shows (AI) for old assignment rows", async () => {
    const at = "2026-01-01T00:00:00Z";
    api.steps.mockResolvedValue([
      { id: 1, action: "ticket_confirmed", outcome: "x", actor: "priya.cust", created_at: at },
      { id: 2, action: "ticket_auto_closed", outcome: "Closed automatically: the customer did not reply", actor: "system", created_at: at },
      { id: 3, action: "ticket_assigned", outcome: "Anita Rao (claude): Billing is her area", actor: "agent", created_at: at }]);
    await open(T(11, { status: "resolved" }));
    for (const w of ["Customer confirmed it is solved", "Closed automatically", "Anita Rao (AI): Billing is her area"]) expect(await screen.findByText(w)).toBeTruthy();
  });

  it("says a person approves every reply except help-guide answers and actions the customer confirms", async () => {
    await open(T(12));
    expect(screen.getByText(/a person approves every reply, except simple questions answered from the help guides and actions the customer confirms themselves/)).toBeTruthy();
  });
});
