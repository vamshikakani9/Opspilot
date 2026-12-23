import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), tickets: vi.fn(), logout: vi.fn(), account: vi.fn(), ticket: vi.fn(), changePlan: vi.fn(), confirmAction: vi.fn(), declineAction: vi.fn(), undoAction: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };
const PLAN = { plan: "ai_pro_monthly", plan_label: "Lumo AI Pro, monthly", status: "active", renews_at: "2027-02-01", paused_until: null };
const ACCOUNT = { plan: PLAN, invoices: [], can_change: true, plan_action: null };

/** Renders the site at a path with the real auth provider and the mocked API. */
function site(path) {
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

/** Builds a ticket page body with a plan card. */
function ticket(card) {
  return { id: 7, subject: "Pause my plan", body: "Please pause it", stage: 3, status: "Replied: waiting for you", team: "Billing team", can_confirm: true, can_reopen: true,
    has_reply: true, created_at: "2027-01-01T10:00:00Z", updated_at: "2027-01-01T10:05:00Z", reopen_note: null, closes_in_seconds: 600, closed_after_seconds: null, attachments: [],
    timeline: [{ label: "Received", at: "2027-01-01T10:00:00Z" }, { label: "With our team", at: null }, { label: "Replied", at: "2027-01-01T10:05:00Z" }, { label: "Solved", at: null }],
    replies: [{ text: "We found your plan.", sent_at: "2027-01-01T10:05:00Z", by_ai: true }], plan_card: card };
}

beforeEach(() => {
  vi.resetAllMocks();
  api.me.mockResolvedValue(CUSTOMER);
  api.tickets.mockResolvedValue([]);
  api.logout.mockResolvedValue({});
});

describe("the Account page", () => {
  it("asks for a confirmation before anything is sent and lets the customer back out", async () => {
    api.account.mockResolvedValue(ACCOUNT);
    site("/account");
    await userEvent.click(await screen.findByRole("button", { name: "Pause for one month" }));
    const box = screen.getByRole("alertdialog");
    expect(box.textContent).toContain("paused for 30 days");
    await userEvent.click(within(box).getByRole("button", { name: "Keep my plan as it is" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(api.changePlan).not.toHaveBeenCalled();
  });

  it("pauses after the customer confirms, then shows the undo note and undoes it", async () => {
    api.account.mockResolvedValueOnce(ACCOUNT);
    api.changePlan.mockResolvedValue({});
    site("/account");
    await userEvent.click(await screen.findByRole("button", { name: "Pause for one month" }));
    api.account.mockResolvedValue({ plan: { ...PLAN, status: "paused", paused_until: "2027-01-31" }, invoices: [], can_change: false,
      plan_action: { id: 3, choice: "pause", status: "confirmed", undo_until: "2027-01-22T10:00:00Z" } });
    await userEvent.click(screen.getByRole("button", { name: "Yes, pause my plan" }));
    expect(api.changePlan).toHaveBeenCalledWith("pause");
    expect((await screen.findByRole("status")).textContent).toContain("Your plan is paused until");
    expect(screen.queryByRole("button", { name: "Pause for one month" })).toBeNull();
    api.undoAction.mockResolvedValue({});
    api.account.mockResolvedValue(ACCOUNT);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(api.undoAction).toHaveBeenCalledWith(3);
    expect(await screen.findByRole("button", { name: "Pause for one month" })).toBeTruthy();
  });

  it("says when the plan ends before cancelling, and sends the choice", async () => {
    api.account.mockResolvedValue(ACCOUNT);
    api.changePlan.mockResolvedValue({});
    site("/account");
    await userEvent.click(await screen.findByRole("button", { name: "Cancel at end of period" }));
    expect(screen.getByRole("alertdialog").textContent).toMatch(/will end on .*2027|will end on .*Feb/);
    await userEvent.click(screen.getByRole("button", { name: "Yes, cancel my plan" }));
    expect(api.changePlan).toHaveBeenCalledWith("cancel");
  });

  it("shows the server's reason when a change is refused", async () => {
    api.account.mockResolvedValue(ACCOUNT);
    api.changePlan.mockRejectedValue(new Error("Your plan can't be changed right now because it is already paused."));
    site("/account");
    await userEvent.click(await screen.findByRole("button", { name: "Pause for one month" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, pause my plan" }));
    expect((await screen.findByRole("alert")).textContent).toContain("already paused");
  });

  it("offers no buttons when the plan cannot be changed or there is no plan", async () => {
    api.account.mockResolvedValue({ ...ACCOUNT, can_change: false });
    const { unmount } = site("/account");
    await screen.findByText(/Lumo AI Pro, monthly/);
    expect(screen.queryByRole("button", { name: "Pause for one month" })).toBeNull();
    unmount();
    api.account.mockResolvedValue({ plan: null, invoices: [], can_change: false, plan_action: null });
    site("/account");
    expect(await screen.findByText(/You don't have Lumo AI Pro/)).toBeTruthy();
  });
});

describe("the plan card on a ticket", () => {
  it("offers both buttons with the suggested one highlighted and confirms the customer's own choice", async () => {
    api.ticket.mockResolvedValue(ticket({ id: 11, choice: "pause", status: "proposed", undo_until: null, highlight: "pause", can_confirm: true, plan: PLAN }));
    api.confirmAction.mockResolvedValue({});
    site("/tickets/7");
    const card = await screen.findByRole("region", { name: "Your AI Pro plan" });
    expect(within(card).getByRole("button", { name: "Pause for one month" }).className).toContain("p-lime");
    expect(within(card).getByRole("button", { name: "Cancel at end of period" }).className).toContain("p-ink");
    await userEvent.click(within(card).getByRole("button", { name: "Cancel at end of period" }));
    await userEvent.click(within(card).getByRole("button", { name: "Yes, cancel my plan" }));
    await waitFor(() => expect(api.confirmAction).toHaveBeenCalledWith(11, "cancel"));
  });

  it("lets the customer say not now", async () => {
    api.ticket.mockResolvedValue(ticket({ id: 11, choice: "pause", status: "proposed", undo_until: null, highlight: null, can_confirm: true, plan: PLAN }));
    api.declineAction.mockResolvedValue({});
    site("/tickets/7");
    await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
    expect(api.declineAction).toHaveBeenCalledWith(11);
  });

  it.each([
    ["confirmed", { undo_until: "2027-01-22T10:00:00Z", choice: "cancel" }, /Your plan will end on/],
    ["declined", {}, /You chose to keep your plan/],
    ["undone", {}, /Undone: your plan is active again/],
    ["expired", {}, /This offer has expired/],
  ])("shows the %s state in words", async (status, extra, words) => {
    api.ticket.mockResolvedValue(ticket({ id: 11, choice: "pause", status, undo_until: null, highlight: null, can_confirm: false, plan: PLAN, ...extra }));
    site("/tickets/7");
    const card = await screen.findByRole("region", { name: "Your AI Pro plan" });
    expect(card.textContent).toMatch(words);
    expect(within(card).queryByRole("button", { name: "Pause for one month" })).toBeNull();
  });

  it("says an offer no longer applies when the plan changed, and never mentions the AI", async () => {
    api.ticket.mockResolvedValue(ticket({ id: 11, choice: "pause", status: "proposed", undo_until: null, highlight: null, can_confirm: false, plan: PLAN }));
    site("/tickets/7");
    const card = await screen.findByRole("region", { name: "Your AI Pro plan" });
    expect(card.textContent).toContain("no longer applies");
    expect(card.textContent.replace(/AI Pro/g, "")).not.toMatch(/\bAI\b/);
  });

  it("shows no card on a ticket without one", async () => {
    api.ticket.mockResolvedValue(ticket(null));
    site("/tickets/7");
    await screen.findByText("Pause my plan");
    expect(screen.queryByRole("region", { name: "Your AI Pro plan" })).toBeNull();
  });
});
