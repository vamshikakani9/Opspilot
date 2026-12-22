import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), tickets: vi.fn(), logout: vi.fn(), account: vi.fn(), ticket: vi.fn(), sendInvoice: vi.fn(), confirmInvoice: vi.fn(), declineInvoice: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };
const INVOICES = [{ invoice_number: "INV-1001", order_number: "LUMO-20001", description: "Lumo Glasses", amount: 349, issued_at: "2027-01-02T10:00:00Z" },
  { invoice_number: "INV-1002", order_number: null, description: "Lumo AI Pro, monthly", amount: 9, issued_at: "2027-01-03T10:00:00Z" }];
const ACCOUNT = { plan: null, invoices: INVOICES, can_change: false, plan_action: null, email_hint: "p***@example.com" };

/** Renders the site at a path with the real auth provider and the mocked API. */
function site(path) {
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

/** Builds a ticket page body with an invoice card. */
function ticket(card) {
  return { id: 7, subject: "Invoice copy", body: "Please", stage: 3, status: "Replied: waiting for you", team: "Billing team", can_confirm: true, can_reopen: true, has_reply: true,
    created_at: "2027-01-01T10:00:00Z", updated_at: "2027-01-01T10:05:00Z", reopen_note: null, closes_in_seconds: 600, closed_after_seconds: null, attachments: [],
    timeline: [{ label: "Received", at: "2027-01-01T10:00:00Z" }, { label: "With our team", at: null }, { label: "Replied", at: "2027-01-01T10:05:00Z" }, { label: "Solved", at: null }],
    replies: [{ text: "We found it.", sent_at: "2027-01-01T10:05:00Z", by_ai: true }], plan_card: null, address_card: null, invoice_card: card };
}

beforeEach(() => {
  vi.resetAllMocks();
  api.me.mockResolvedValue(CUSTOMER);
  api.tickets.mockResolvedValue([]);
  api.logout.mockResolvedValue({});
});

describe("invoices on the Account page", () => {
  it("asks first, names the masked email and says it cannot be taken back, then sends", async () => {
    api.account.mockResolvedValue(ACCOUNT);
    api.sendInvoice.mockResolvedValue({ message: "A copy of INV-1001 was sent to p***@example.com." });
    site("/account");
    const first = await screen.findAllByRole("button", { name: "Send me a copy" });
    expect(first).toHaveLength(2);
    await userEvent.click(first[0]);
    const box = screen.getByRole("alertdialog");
    expect(box.textContent).toContain("p***@example.com");
    expect(box.textContent).toContain("can't be taken back");
    expect(api.sendInvoice).not.toHaveBeenCalled();
    await userEvent.click(within(box).getByRole("button", { name: "Yes, send it" }));
    expect(api.sendInvoice).toHaveBeenCalledWith("INV-1001");
    expect((await screen.findByRole("status")).textContent).toContain("was sent to p***@example.com");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("closes the confirm box after a send, lets the customer back out, shows the server's reason, and hides the buttons with no email", async () => {
    api.account.mockResolvedValue(ACCOUNT);
    api.sendInvoice.mockRejectedValue(new Error("This invoice was already sent to you three times today. Please try again tomorrow."));
    const { unmount } = site("/account");
    await userEvent.click((await screen.findAllByRole("button", { name: "Send me a copy" }))[0]);
    await userEvent.click(screen.getByRole("button", { name: "No, don't send it" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await userEvent.click(screen.getAllByRole("button", { name: "Send me a copy" })[0]);
    await userEvent.click(screen.getByRole("button", { name: "Yes, send it" }));
    expect((await screen.findByRole("alert")).textContent).toContain("three times today");
    unmount();
    api.account.mockResolvedValue({ ...ACCOUNT, email_hint: null });
    site("/account");
    await screen.findByText("INV-1001");
    expect(screen.queryByRole("button", { name: "Send me a copy" })).toBeNull();
  });
});

describe("the invoice card on a ticket", () => {
  it("offers the copy and confirms it, or lets the customer say not now", async () => {
    api.ticket.mockResolvedValue(ticket({ id: 11, invoice_number: "INV-1001", status: "proposed", can_confirm: true, email_hint: "p***@example.com" }));
    api.confirmInvoice.mockResolvedValue({});
    api.declineInvoice.mockResolvedValue({});
    site("/tickets/7");
    const card = within(await screen.findByRole("region", { name: "Your invoice" }));
    await userEvent.click(card.getByRole("button", { name: "Send me a copy" }));
    await userEvent.click(card.getByRole("button", { name: "Yes, send it" }));
    await waitFor(() => expect(api.confirmInvoice).toHaveBeenCalledWith(11));
    await userEvent.click(card.getByRole("button", { name: "Not now" }));
    expect(api.declineInvoice).toHaveBeenCalledWith(11);
  });

  it.each([
    ["confirmed", true, /A copy of INV-1001 was sent to p\*\*\*@example.com/],
    ["declined", false, /You chose not to receive a copy/],
    ["expired", false, /This offer has expired/],
    ["proposed", false, /no longer applies/],
  ])("shows the %s state in words with no send button and never says AI", async (status, can, words) => {
    api.ticket.mockResolvedValue(ticket({ id: 11, invoice_number: "INV-1001", status, can_confirm: can && false, email_hint: "p***@example.com" }));
    site("/tickets/7");
    const card = await screen.findByRole("region", { name: "Your invoice" });
    expect(card.textContent).toMatch(words);
    expect(within(card).queryByRole("button", { name: "Send me a copy" })).toBeNull();
    expect(card.textContent).not.toMatch(/\bAI\b/);
  });

  it("shows no card on a ticket without one", async () => {
    api.ticket.mockResolvedValue(ticket(null));
    site("/tickets/7");
    await screen.findByText("Invoice copy");
    expect(screen.queryByRole("region", { name: "Your invoice" })).toBeNull();
  });
});
