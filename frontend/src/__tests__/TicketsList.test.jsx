import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Tickets, { greeting, nextStep } from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: { health: vi.fn(), backlogStatus: vi.fn(), startBacklog: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), customers: vi.fn(), team: vi.fn() },
}));

const LEAD = { id: 5, username: "sara.lead", display_name: "Sara Thomas", role: "ops_lead" };
const ANITA = { id: 1, username: "anita.ops", display_name: "Anita Rao", role: "ops_specialist" };
const base = { customer_email: "c@x.com", created_at: "2026-01-01T00:00:00", priority: "medium", sentiment: "neutral", body: "b", category: "billing", summary: null };
const T = (id, over) => ({ ...base, id, subject: `Ticket ${id}`, status: "triaged", assigned_to: 1, assignee_name: "Anita Rao", assignment_source: "claude", assignment_reason: null, ...over });
const IDLE = { running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [], started_at: null, finished_at: null };
const rows = () => within(screen.getByRole("table")).getAllByRole("row").slice(1);
const kpi = (label) => [...document.querySelectorAll(".tk-kpi")].find((el) => el.querySelector(".tk-kpi-label").textContent === label)?.querySelector("strong").textContent;

beforeEach(() => {
  vi.clearAllMocks();
  api.tickets.mockResolvedValue([T(1), T(2, { status: "new" })]);
  api.team.mockResolvedValue([]);
  api.customers.mockResolvedValue([]);
  api.health.mockResolvedValue({ auto_triage: true });
  api.backlogStatus.mockResolvedValue(IDLE);
  api.steps.mockResolvedValue([]);
});

describe("nextStep", () => {
  const rahul = { assigned_to: 2, assignee_name: "Rahul Verma" };
  it.each([
    ["resolved", {}, ANITA, "Done", false],
    ["new", {}, ANITA, "Analyse with AI", true],
    ["triaged", {}, ANITA, "Draft a reply", true],
    ["drafted", {}, ANITA, "Review draft", true],
  ])("%s ticket owned by me", (status, over, user, label, action) => {
    expect(nextStep(T(1, { status, ...over }), user)).toEqual({ label, action });
  });
  it("shows who has a draft the person may not decide, but lets the lead review it", () => {
    expect(nextStep(T(1, { status: "drafted", ...rahul }), ANITA)).toEqual({ label: "With Rahul", action: false });
    expect(nextStep(T(1, { status: "drafted", ...rahul }), LEAD)).toEqual({ label: "Review draft", action: true });
  });
  it("sends an unowned open ticket to the lead, who gets a button", () => {
    const orphan = T(1, { assigned_to: null, assignee_name: null });
    expect(nextStep(orphan, LEAD)).toEqual({ label: "Assign", action: true });
    expect(nextStep(orphan, ANITA)).toEqual({ label: "Waiting for the ops lead", action: false });
  });
  it("a resolved ticket is done even with no owner", () => {
    expect(nextStep(T(1, { status: "resolved", assigned_to: null }), LEAD).label).toBe("Done");
  });
});

describe("greeting", () => {
  it.each([[0, "Good morning"], [11, "Good morning"], [12, "Good afternoon"], [17, "Good afternoon"], [18, "Good evening"], [23, "Good evening"]])("hour %i", (h, text) => {
    expect(greeting(h)).toBe(text);
  });
});

describe("Tickets list design", () => {
  it("greets by first name and states the role and the person's own load", async () => {
    render(<Tickets user={ANITA} />);
    await screen.findByText("Ticket 1");
    expect(screen.getByText(/^Good (morning|afternoon|evening), Anita$/)).toBeTruthy();
    expect(screen.getByText("Specialist · 2 open tickets assigned to you")).toBeTruthy();
  });

  it("shows real totals: a specialist sees Assigned to you, the lead sees Needs a lead", async () => {
    api.tickets.mockResolvedValue([T(1), T(2, { status: "drafted" }), T(3, { status: "resolved" }), T(4, { assigned_to: null, assignee_name: null }), T(5, { priority: "urgent", assigned_to: 2 })]);
    const { unmount } = render(<Tickets user={ANITA} />);
    await screen.findByText("Ticket 1");
    expect(kpi("Open tickets")).toBe("4");
    expect(kpi("High priority")).toBe("1");
    expect(kpi("Drafts awaiting approval")).toBe("1");
    expect(kpi("Assigned to you")).toBe("2");
    expect(kpi("Needs a lead")).toBeUndefined();
    unmount();
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(kpi("Needs a lead")).toBe("1");
    expect(kpi("Assigned to you")).toBeUndefined();
  });

  it("shows the stored AI summary, and says so in words when there is none", async () => {
    api.tickets.mockResolvedValue([T(1, { summary: "Customer was charged twice." }), T(2, { status: "new" }), T(3, { summary: null })]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Customer was charged twice.");
    expect(screen.getByText("Not analysed yet")).toBeTruthy();
    expect(screen.getByText("No summary")).toBeTruthy();
  });

  it("puts priority, status and next step in words in each row, and the next-step button opens the ticket", async () => {
    const onOpen = vi.fn();
    api.tickets.mockResolvedValue([T(1, { priority: "high", status: "triaged" })]);
    api.ticket.mockResolvedValue({ ...T(1), replies: [], attachments: [] });
    render(<Tickets user={ANITA} openId={null} onOpened={onOpen} />);
    await screen.findByText("Ticket 1");
    const row = rows()[0];
    expect(within(row).getByText("High")).toBeTruthy();
    expect(within(row).getByText("Analysed")).toBeTruthy();
    fireEvent.click(within(row).getByRole("button", { name: "Draft a reply" }));
    expect(await screen.findByText("Conversation")).toBeTruthy();   // the ticket page opened
  });

  it("finds a ticket by its number, with or without #", async () => {
    api.tickets.mockResolvedValue([T(14799, { subject: "Where is my parcel" }), T(14800, { subject: "Other thing" })]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Where is my parcel");
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "#14799" } });
    expect(screen.queryByText("Other thing")).toBeNull();
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "14800" } });
    expect(screen.getByText("Other thing")).toBeTruthy();
    expect(screen.queryByText("Where is my parcel")).toBeNull();
  });

  it("does not say Claude anywhere on the list", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(document.body.textContent).not.toMatch(/Claude/);
  });

  it("moves between tabs with the arrow keys, Home and End, and only the selected tab is in the tab order", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    const tab = (name) => screen.getByRole("tab", { name });
    expect(tab(/All tickets/).getAttribute("tabindex")).toBe("0");
    expect(tab(/My queue/).getAttribute("tabindex")).toBe("-1");
    fireEvent.keyDown(tab(/All tickets/), { key: "ArrowRight" });
    expect(tab(/Needs a lead/).getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(tab(/Needs a lead/));
    fireEvent.keyDown(tab(/Needs a lead/), { key: "ArrowRight" });
    expect(tab(/My queue/).getAttribute("aria-selected")).toBe("true");   // wraps round
    fireEvent.keyDown(tab(/My queue/), { key: "End" });
    expect(tab(/Needs a lead/).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(tab(/Needs a lead/), { key: "Home" });
    expect(tab(/My queue/).getAttribute("aria-selected")).toBe("true");
  });
});

describe("Tickets list states", () => {
  it("shows a loading state in words while the first load runs", async () => {
    api.tickets.mockReturnValue(new Promise(() => {}));
    render(<Tickets user={ANITA} />);
    const status = await screen.findByText("Loading tickets…");
    expect(status.closest("[role=status]")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("explains a failed load with the server's message and retries on request", async () => {
    api.tickets.mockRejectedValueOnce(new Error("Backend is down"));
    render(<Tickets user={ANITA} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Couldn't load tickets.");
    expect(alert.textContent).toContain("Backend is down");
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Ticket 1")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps the tickets already loaded when a later refresh fails, and says so", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<Tickets user={LEAD} />);
      await screen.findByText("Ticket 1");
      api.tickets.mockRejectedValue(new Error("Timed out"));
      await vi.advanceTimersByTimeAsync(10500);
      const alert = await screen.findByRole("alert");
      expect(alert.textContent).toContain("Couldn't refresh the list (Timed out)");
      expect(screen.getByText("Ticket 1")).toBeTruthy();
    } finally { vi.useRealTimers(); }
  });

  it("says an empty My queue is empty and offers All tickets", async () => {
    api.tickets.mockResolvedValue([T(1, { assigned_to: 2, assignee_name: "Rahul Verma" })]);
    render(<Tickets user={ANITA} />);
    expect(await screen.findByText("Your queue is empty.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "See all tickets" }));
    expect(await screen.findByText("Ticket 1")).toBeTruthy();
  });

  it("says Needs a lead is at zero when every open ticket has an owner", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    fireEvent.click(screen.getByRole("tab", { name: /Needs a lead/ }));
    expect(screen.getByText("Nothing needs a lead.")).toBeTruthy();
    expect(screen.getByText("Every open ticket has an owner.")).toBeTruthy();
    expect(screen.getByRole("tab", { name: /Needs a lead/ }).textContent).toContain("0");
  });

  it("says nothing matched the filters and clears them with one button", async () => {
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    fireEvent.change(screen.getByLabelText("Search tickets"), { target: { value: "zzz" } });
    expect(screen.getByText("No tickets match.")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Clear filters" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByText("Ticket 1")).toBeTruthy();
    expect((screen.getByLabelText("Search tickets")).value).toBe("");
  });

  it("says there are no tickets at all when the list is empty", async () => {
    api.tickets.mockResolvedValue([]);
    render(<Tickets user={LEAD} />);
    expect(await screen.findByText("No tickets yet.")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });
});

describe("Role line and highlighted tiles", () => {
  const orphan = (id) => T(id, { assigned_to: null, assignee_name: null });
  const tile = (label) => [...document.querySelectorAll(".tk-kpi")].find((el) => el.querySelector(".tk-kpi-label").textContent === label);

  it.each([[[], "0 open tickets assigned to you"], [[T(1)], "1 open ticket assigned to you"], [[T(1), T(2)], "2 open tickets assigned to you"]])(
    "tells a specialist their own count in the right number (%#)", async (rows, text) => {
      api.tickets.mockResolvedValue(rows);
      render(<Tickets user={ANITA} />);
      expect(await screen.findByText(`Specialist · ${text}`)).toBeTruthy();
    });

  it.each([[[], "0 tickets need a lead"], [[orphan(1)], "1 ticket needs a lead"], [[orphan(1), orphan(2)], "2 tickets need a lead"]])(
    "tells the lead how many tickets need a lead, in the right number (%#)", async (rows, text) => {
      api.tickets.mockResolvedValue(rows);
      render(<Tickets user={LEAD} />);
      expect(await screen.findByText(`Ops lead · ${text}`)).toBeTruthy();
    });

  it("does not count resolved or owned tickets in the lead's line", async () => {
    api.tickets.mockResolvedValue([orphan(1), T(2, { status: "resolved", assigned_to: null }), T(3)]);
    render(<Tickets user={LEAD} />);
    expect(await screen.findByText("Ops lead · 1 ticket needs a lead")).toBeTruthy();
  });

  it("puts the text Needs a lead in the tab, the tile and the row badge, each found in its own place", async () => {
    api.tickets.mockResolvedValue([orphan(1)]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(within(screen.getByRole("tablist")).getByRole("tab", { name: /Needs a lead/ })).toBeTruthy();
    expect(tile("Needs a lead").querySelector("strong").textContent).toBe("1");
    expect(within(screen.getByRole("table")).getByText("Needs a lead")).toBeTruthy();
  });

  it("highlights a tile only while its count is above zero", async () => {
    api.tickets.mockResolvedValue([T(1)]);   // no drafts, nothing without an owner
    const { unmount } = render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(tile("Drafts awaiting approval").classList.contains("featured")).toBe(false);
    expect(tile("Needs a lead").classList.contains("featured")).toBe(false);
    unmount();
    api.tickets.mockResolvedValue([T(1, { status: "drafted" }), orphan(2)]);
    render(<Tickets user={LEAD} />);
    await screen.findByText("Ticket 1");
    expect(tile("Drafts awaiting approval").classList.contains("featured")).toBe(true);
    expect(tile("Needs a lead").classList.contains("featured")).toBe(true);
    expect(tile("Open tickets").classList.contains("featured")).toBe(false);
  });
});
