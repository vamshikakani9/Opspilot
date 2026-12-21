import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Tickets from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: {
    health: vi.fn(), backlogStatus: vi.fn(), startBacklog: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), customers: vi.fn(), team: vi.fn(),
    reassign: vi.fn(), approve: vi.fn(), reject: vi.fn(), regenerate: vi.fn(), triage: vi.fn(), draft: vi.fn(), updateTicket: vi.fn(),
  },
}));

const LEAD = { id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" };
const ANITA = { id: 1, username: "anita.ops", display_name: "Anita Rao", role: "ops_specialist" };
const base = { customer_email: "c@x.com", created_at: "2026-01-01T00:00:00", priority: "medium", sentiment: "neutral", body: "b", category: "billing" };
const T = (id, over) => ({ ...base, id, subject: `Ticket ${id}`, status: "triaged", assigned_to: null, assignee_name: null, assignment_source: null, assignment_reason: null, ...over });
const mine = T(1, { assigned_to: 1, assignee_name: "Anita Rao", assignment_source: "claude", assignment_reason: "Billing is her main area." });
const theirs = T(2, { assigned_to: 2, assignee_name: "Rahul Verma", assignment_source: "fallback" });
const waiting = T(3, { assignment_source: "needs_lead", assignment_reason: "No specialist has capacity" });
const legacy = T(4, { subject: "Old ticket" });
const done = T(5, { status: "resolved", assigned_to: 1, assignee_name: "Anita Rao", assignment_source: "claude" });
const doneNoOwner = T(6, { status: "resolved" });
const TEAM = [
  { id: 1, display_name: "Anita Rao", username: "anita.ops", role: "ops_specialist", open_count: 3, max_open: 8, free: 5, main: ["billing"], also: ["account"] },
  { id: 2, display_name: "Rahul Verma", username: "rahul.ops", role: "ops_specialist", open_count: 8, max_open: 8, free: 0, main: ["technical", "billing"], also: [] },
  { id: 3, display_name: "Vikram Singh", username: "vikram.ops", role: "ops_specialist", open_count: 2, max_open: 8, free: 6, main: ["shipping"], also: ["billing"] },
  { id: 4, display_name: "Meera Iyer", username: "meera.ops", role: "ops_specialist", open_count: 1, max_open: 8, free: 7, main: ["account"], also: ["technical"] },
  { id: 5, display_name: "Sara Thomas", username: "sara.lead", role: "ops_lead", open_count: 2, max_open: 5, free: 3, main: ["other"], also: ["billing", "account", "shipping", "technical"] },
];
const IDLE = { running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [], started_at: null, finished_at: null };

beforeEach(() => {
  vi.clearAllMocks();
  api.tickets.mockResolvedValue([mine, theirs, waiting, legacy, done, doneNoOwner]);
  api.team.mockResolvedValue(TEAM);
  api.customers.mockResolvedValue([]);
  api.health.mockResolvedValue({ auto_triage: true });
  api.backlogStatus.mockResolvedValue(IDLE);
  api.steps.mockResolvedValue([]);
  api.reassign.mockResolvedValue({ ticket_id: 1 });
});

const rows = () => within(screen.getByRole("table")).getAllByRole("row").slice(1).map((r) => r.textContent);

describe("Tickets list queues", () => {
  it("opens a specialist on My queue with only their open tickets and a count", async () => {
    render(<Tickets user={ANITA} />);
    expect(await screen.findByText("Ticket 1")).toBeTruthy();
    expect(rows()).toHaveLength(1);
    expect(screen.getByRole("tab", { name: /My queue/ }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tab", { name: "My queue 1" })).toBeTruthy();   // the resolved ticket is not counted
  });

  it("shows a specialist everything under All tickets but not the Needs a lead tab or the batch panel", async () => {
    render(<Tickets user={ANITA} />);
    fireEvent.click(await screen.findByRole("tab", { name: /All tickets/ }));
    expect(rows()).toHaveLength(6);
    expect(screen.queryByRole("tab", { name: /Needs a lead/ })).toBeNull();
    expect(screen.queryByText(/Analyse all new tickets/)).toBeNull();
  });

  it("opens the lead on All tickets and shows the batch panel", async () => {
    render(<Tickets user={LEAD} />);
    expect(await screen.findByText("Ticket 1")).toBeTruthy();
    expect(rows()).toHaveLength(6);
    expect(screen.getByRole("tab", { name: /All tickets/ }).getAttribute("aria-selected")).toBe("true");
    expect(await screen.findByText(/Analyse all new tickets|Analyse all/)).toBeTruthy();
  });

  it("counts every open ticket nobody owns under Needs a lead, whatever its source, and not resolved ones", async () => {
    render(<Tickets user={LEAD} />);
    const tab = await screen.findByRole("tab", { name: "Needs a lead 2" });
    fireEvent.click(tab);
    expect(rows()).toHaveLength(2);
    expect(rows().some((r) => r.includes("Old ticket")) && rows().some((r) => r.includes("Ticket 3"))).toBe(true);   // the legacy one too
  });

  it("says when a queue is empty", async () => {
    api.tickets.mockResolvedValue([done]);
    render(<Tickets user={ANITA} />);
    expect(await screen.findByText("Your queue is empty.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /All tickets/ }));
    expect(rows()).toHaveLength(1);
  });

  it("shows who owns each ticket, or Needs a lead for an open one nobody owns, and a dash for a resolved one", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    const byTicket = Object.fromEntries(rows().map((r) => [r.match(/Ticket \d|Old ticket/)[0], r]));
    expect(byTicket["Ticket 1"]).toContain("Anita Rao");
    expect(byTicket["Ticket 2"]).toContain("Rahul Verma");
    expect(byTicket["Ticket 3"]).toContain("Needs a lead");
    expect(byTicket["Old ticket"]).toContain("Needs a lead");
    expect(byTicket["Ticket 6"]).not.toContain("Needs a lead");
  });
});

describe("Team load and filters", () => {
  it("shows each person's load, says full in words, and filters by clicking a person", async () => {
    render(<Tickets user={LEAD} />);
    const group = await screen.findByRole("group", { name: "Team load" });
    expect(within(group).getByRole("button", { name: /Anita Rao 3\/8/ })).toBeTruthy();
    const rahul = within(group).getByRole("button", { name: /Rahul Verma 8\/8 full/ });
    fireEvent.click(rahul);
    expect(rahul.getAttribute("aria-pressed")).toBe("true");
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toContain("Rahul Verma");
    fireEvent.click(rahul);
    expect(rows()).toHaveLength(6);
  });

  it("filters by assignee (Me, Unassigned) and by category", async () => {
    api.tickets.mockResolvedValue([mine, theirs, T(7, { category: "shipping" }), legacy]);
    render(<Tickets user={ANITA} />);
    fireEvent.click(await screen.findByRole("tab", { name: /All tickets/ }));
    fireEvent.change(screen.getByLabelText("Assignee"), { target: { value: "me" } });
    expect(rows()).toHaveLength(1);
    fireEvent.change(screen.getByLabelText("Assignee"), { target: { value: "none" } });
    expect(rows()).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Category"), { target: { value: "shipping" } });
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toContain("Ticket 7");
  });
});

describe("Filters never narrow the list silently", () => {
  it("keeps the Assignee dropdown in step with the signed-in user's own load chip, and says how many tickets are shown", async () => {
    render(<Tickets user={ANITA} />);
    fireEvent.click(await screen.findByRole("tab", { name: /All tickets/ }));
    expect(rows()).toHaveLength(6);
    const chip = await screen.findByRole("button", { name: /Anita Rao 3\/8/ });
    fireEvent.click(chip);
    expect(rows()).toHaveLength(2);   // Anita's own tickets, resolved ones included
    expect(screen.getByLabelText("Assignee").selectedOptions[0].textContent).toBe("Me");   // not "Anyone"
    expect(screen.getByText(/Showing 2 of 6 tickets/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(rows()).toHaveLength(6);
    expect(screen.queryByText(/Showing \d+ of/)).toBeNull();
    expect(screen.getByLabelText("Assignee").selectedOptions[0].textContent).toBe("Anyone");
  });

  it("shows another person's name in the dropdown when their chip is pressed", async () => {
    render(<Tickets user={ANITA} />);
    fireEvent.click(await screen.findByRole("tab", { name: /All tickets/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Rahul Verma 8\/8/ }));
    expect(screen.getByLabelText("Assignee").selectedOptions[0].textContent).toBe("Rahul Verma");
  });

  it("lists every ticket under All tickets, whoever owns it, with the filters at their defaults", async () => {
    render(<Tickets user={ANITA} />);
    fireEvent.click(await screen.findByRole("tab", { name: /All tickets/ }));
    expect(rows()).toHaveLength(6);
    expect(screen.queryByText(/Showing \d+ of/)).toBeNull();
    for (const subject of ["Ticket 1", "Ticket 2", "Ticket 3", "Old ticket", "Ticket 5", "Ticket 6"]) expect(screen.getByText(subject)).toBeTruthy();
  });

  it("keeps the Assignee and Category dropdowns together in one row container", async () => {
    render(<Tickets user={ANITA} />);
    const assignee = await screen.findByLabelText("Assignee");
    expect(assignee.closest(".tk-selects")).toBe(screen.getByLabelText("Category").closest(".tk-selects"));
    expect(assignee.closest(".tk-selects")).not.toBeNull();
  });
});

describe("Ticket page: assignment", () => {
  const detail = (over) => ({ ...mine, replies: [], attachments: [], security_flags: [], assigned_at: "2026-01-01T00:00:00", can_decide: true, can_reassign: true, ...over });
  const open = async (user, t) => {
    api.ticket.mockResolvedValue(t);
    render(<Tickets user={user} />);
    fireEvent.click(await screen.findByText("Ticket 1"));
    return screen.findByText("Assignment");
  };

  it("shows the assignee, how it was assigned and why", async () => {
    await open(LEAD, detail());
    const card = screen.getByText("Assignment").closest(".card");
    expect(card.textContent).toContain("Anita Rao");
    expect(card.textContent).toContain("Assigned by Claude");
    expect(card.textContent).toContain("Billing is her main area.");
  });

  it.each([
    [T(1, { assignment_source: null }), "Created before auto-assignment"],
    [T(1, { assignment_source: "needs_lead", assignment_reason: "AI analysis not configured" }), "AI analysis not configured"],
    [T(1, { assignment_source: "needs_lead", assignment_reason: "No specialist has capacity" }), "No specialist has capacity"],
  ])("says in words why an unassigned ticket has no owner", async (t, words) => {
    await open(LEAD, detail({ ...t, assigned_to: null, assignee_name: null }));
    const card = screen.getByText("Assignment").closest(".card");
    expect(card.textContent).toContain("Needs a lead");
    expect(card.textContent).toContain(words);
  });

  it("offers only people who cover the category, not the current assignee, and hides full ones from a specialist", async () => {
    await open(ANITA, detail());
    const names = [...screen.getByLabelText("Reassign to").querySelectorAll("option")].map((o) => o.textContent);
    expect(names).toEqual(["Choose a person", "Vikram Singh · 2/8", "Sara Thomas · 2/5"]);   // Rahul is full, Meera does not cover billing
  });

  it("lets the lead see full people, marked in words", async () => {
    await open(LEAD, detail());
    const names = [...screen.getByLabelText("Reassign to").querySelectorAll("option")].map((o) => o.textContent);
    expect(names).toContain("Rahul Verma · 8/8 · full");
  });

  it("hides the reassign form when the user may not reassign", async () => {
    await open(ANITA, detail({ can_reassign: false, can_decide: false }));
    expect(screen.queryByLabelText("Reassign to")).toBeNull();
  });

  it("asks for a person and a reason before sending anything", async () => {
    await open(LEAD, detail());
    fireEvent.click(screen.getByRole("button", { name: "Reassign" }));
    expect(await screen.findByText("Choose who should get this ticket.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Reassign to"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Reassign" }));
    expect(await screen.findByText(/Give a short reason/)).toBeTruthy();
    expect(api.reassign).not.toHaveBeenCalled();
  });

  it("sends the choice with the reason and reloads the ticket", async () => {
    await open(LEAD, detail());
    fireEvent.change(screen.getByLabelText("Reassign to"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "  Anita is out  " } });
    fireEvent.click(screen.getByRole("button", { name: "Reassign" }));
    await waitFor(() => expect(api.reassign).toHaveBeenCalledWith(1, { assignee_id: 3, reason: "Anita is out", allow_over_capacity: false }));
    await waitFor(() => expect(api.ticket.mock.calls.length).toBeGreaterThan(1));
  });

  it("uses the word Assign when nobody owns the ticket", async () => {
    await open(LEAD, detail({ assigned_to: null, assignee_name: null, assignment_source: "needs_lead" }));
    expect(screen.getByRole("button", { name: "Assign" })).toBeTruthy();
  });

  it("tells the lead to analyse the ticket or set a category first when it has none", async () => {
    await open(LEAD, detail({ assigned_to: null, assignee_name: null, category: null }));
    expect(screen.getByText(/Analyse the ticket or set its category first/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Assign" })).toBeNull();
  });

  it("shows the lead a warning on a capacity refusal and sends the override only after Assign anyway", async () => {
    api.reassign.mockRejectedValueOnce(Object.assign(new Error("zz is at capacity (8/8)"), { status: 409, code: "capacity" }));
    await open(LEAD, detail());
    fireEvent.change(screen.getByLabelText("Reassign to"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Needs his skills" } });
    fireEvent.click(screen.getByRole("button", { name: "Reassign" }));
    expect(await screen.findByText("Rahul Verma is at capacity (8/8). Assigning anyway puts them over their limit.")).toBeTruthy();
    expect(api.reassign).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Assign anyway" }));
    await waitFor(() => expect(api.reassign).toHaveBeenLastCalledWith(1, { assignee_id: 2, reason: "Needs his skills", allow_over_capacity: true }));
  });

  it("shows a specialist only the message on a refusal, with no override", async () => {
    api.reassign.mockRejectedValueOnce(Object.assign(new Error("vikram.ops is at capacity (8/8)"), { status: 409, code: "capacity" }));
    await open(ANITA, detail());
    fireEvent.change(screen.getByLabelText("Reassign to"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Better fit" } });
    fireEvent.click(screen.getByRole("button", { name: "Reassign" }));
    expect(await screen.findByText("vikram.ops is at capacity (8/8)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Assign anyway" })).toBeNull();
  });

  it("disables approve, reject and regenerate, with the reason in words, when the user may not decide", async () => {
    const pending = { id: 9, status: "pending", draft: "Hello", reviewer: null };
    await open(ANITA, detail({ can_decide: false, can_reassign: false, replies: [pending], assigned_to: 2, assignee_name: "Rahul Verma" }));
    for (const name of [/Approve/, "Reject", "Regenerate"]) expect(screen.getByRole("button", { name }).disabled).toBe(true);
    expect(screen.getByText("Only Rahul Verma or the ops lead can approve this draft.")).toBeTruthy();
  });

  it("says only the lead can approve while nobody is assigned", async () => {
    const pending = { id: 9, status: "pending", draft: "Hello", reviewer: null };
    await open(ANITA, detail({ can_decide: false, can_reassign: false, replies: [pending], assigned_to: null, assignee_name: null }));
    expect(screen.getByText("Only the ops lead can approve this draft until someone is assigned.")).toBeTruthy();
  });

  it("keeps the buttons on when the user may decide", async () => {
    const pending = { id: 9, status: "pending", draft: "Hello", reviewer: null };
    await open(LEAD, detail({ replies: [pending] }));
    expect(screen.getByRole("button", { name: /Approve/ }).disabled).toBe(false);
    expect(screen.queryByText(/can approve this draft/)).toBeNull();
  });
});
