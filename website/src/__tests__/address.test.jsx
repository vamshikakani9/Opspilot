import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), tickets: vi.fn(), logout: vi.fn(), orders: vi.fn(), ticket: vi.fn(), changeAddress: vi.fn(), confirmAddress: vi.fn(), declineAddress: vi.fn(), undoAddress: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };
const ORDER = { order_number: "LUMO-20001", items: "Lumo Glasses", status: "packed", carrier: null, tracking_number: null, estimated_delivery: "2027-01-05", delivered_at: null, can_change_address: true, address_undo: null };

/** Renders the site at a path with the real auth provider and the mocked API. */
function site(path) {
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

/** Fills the address form with a full address and the password. */
async function fill(scope) {
  await userEvent.type(scope.getByLabelText("Address line 1"), "22 New Street");
  await userEvent.type(scope.getByLabelText("City"), "Newtown");
  await userEvent.type(scope.getByLabelText("Postcode"), "NW1 2AB");
  await userEvent.type(scope.getByLabelText("Country"), "Newland");
  await userEvent.type(scope.getByLabelText(/Your password/), "secret-pass");
}

/** Builds a ticket page body with an address card. */
function ticket(card) {
  return { id: 7, subject: "Change my address", body: "Please", stage: 3, status: "Replied: waiting for you", team: "Support", can_confirm: true, can_reopen: true, has_reply: true,
    created_at: "2027-01-01T10:00:00Z", updated_at: "2027-01-01T10:05:00Z", reopen_note: null, closes_in_seconds: 600, closed_after_seconds: null, attachments: [],
    timeline: [{ label: "Received", at: "2027-01-01T10:00:00Z" }, { label: "With our team", at: null }, { label: "Replied", at: "2027-01-01T10:05:00Z" }, { label: "Solved", at: null }],
    replies: [{ text: "We found it.", sent_at: "2027-01-01T10:05:00Z", by_ai: true }], plan_card: null, address_card: card };
}

beforeEach(() => {
  vi.resetAllMocks();
  api.me.mockResolvedValue(CUSTOMER);
  api.tickets.mockResolvedValue([]);
  api.logout.mockResolvedValue({});
});

describe("the Orders page", () => {
  it("shows the button only for an order that can change and starts with an empty form", async () => {
    api.orders.mockResolvedValue([ORDER, { ...ORDER, order_number: "LUMO-20002", status: "shipped", can_change_address: false }]);
    site("/orders");
    await screen.findByText("LUMO-20001");
    expect(screen.getAllByRole("button", { name: "Change delivery address" })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Change delivery address" }));
    const form = within(screen.getByRole("form", { name: /LUMO-20001/ }));
    expect(form.getByLabelText("Address line 1").value).toBe("");
    expect(form.getByLabelText(/Your password/).type).toBe("password");
  });

  it("asks for a confirmation, then sends the address and password, and offers Undo", async () => {
    api.orders.mockResolvedValueOnce([ORDER]);
    api.changeAddress.mockResolvedValue({});
    site("/orders");
    await userEvent.click(await screen.findByRole("button", { name: "Change delivery address" }));
    const form = within(screen.getByRole("form", { name: /LUMO-20001/ }));
    expect(form.getByRole("button", { name: "Review the change" }).disabled).toBe(true);
    await fill(form);
    await userEvent.click(form.getByRole("button", { name: "Review the change" }));
    expect(api.changeAddress).not.toHaveBeenCalled();
    api.orders.mockResolvedValue([{ ...ORDER, can_change_address: true, address_undo: { id: 9, undo_until: "2027-01-22T10:00:00Z" } }]);
    await userEvent.click(screen.getByRole("button", { name: "Yes, change my address" }));
    expect(api.changeAddress).toHaveBeenCalledWith("LUMO-20001", { line1: "22 New Street", line2: "", city: "Newtown", postcode: "NW1 2AB", country: "Newland", password: "secret-pass" });
    expect((await screen.findByRole("status")).textContent).toContain("was changed");
    api.undoAddress.mockResolvedValue({});
    api.orders.mockResolvedValue([ORDER]);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(api.undoAddress).toHaveBeenCalledWith(9);
  });

  it("lets the customer back out and shows the server's reason when refused", async () => {
    api.orders.mockResolvedValue([ORDER]);
    api.changeAddress.mockRejectedValue(new Error("That password is not correct."));
    site("/orders");
    await userEvent.click(await screen.findByRole("button", { name: "Change delivery address" }));
    const form = within(screen.getByRole("form", { name: /LUMO-20001/ }));
    await fill(form);
    await userEvent.click(form.getByRole("button", { name: "Review the change" }));
    await userEvent.click(screen.getByRole("button", { name: "Keep my current address" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await userEvent.click(form.getByRole("button", { name: "Review the change" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, change my address" }));
    expect((await screen.findByRole("alert")).textContent).toContain("password is not correct");
  });
});

describe("the address card on a ticket", () => {
  it("offers the form and confirms with the typed address", async () => {
    api.ticket.mockResolvedValue(ticket({ id: 11, order_number: "LUMO-20001", status: "proposed", undo_until: null, can_confirm: true, order_status: "packed" }));
    api.confirmAddress.mockResolvedValue({});
    site("/tickets/7");
    const card = within(await screen.findByRole("region", { name: "Your delivery address" }));
    expect(card.getByText(/type it here, not in the ticket/)).toBeTruthy();
    await fill(card);
    await userEvent.click(card.getByRole("button", { name: "Review the change" }));
    await userEvent.click(card.getByRole("button", { name: "Yes, change my address" }));
    await waitFor(() => expect(api.confirmAddress).toHaveBeenCalledWith(11, expect.objectContaining({ line1: "22 New Street", password: "secret-pass" })));
  });

  it("lets the customer decline", async () => {
    api.ticket.mockResolvedValue(ticket({ id: 11, order_number: "LUMO-20001", status: "proposed", undo_until: null, can_confirm: true, order_status: "packed" }));
    api.declineAddress.mockResolvedValue({});
    site("/tickets/7");
    const card = within(await screen.findByRole("region", { name: "Your delivery address" }));
    await userEvent.click(card.getByRole("button", { name: "Cancel" }));
    expect(api.declineAddress).toHaveBeenCalledWith(11);
  });

  it.each([
    ["confirmed", { undo_until: "2027-01-22T10:00:00Z" }, /was changed/],
    ["declined", {}, /keep the delivery address as it is/],
    ["undone", {}, /previous delivery address of LUMO-20001 is back/],
    ["expired", {}, /This offer has expired/],
    ["proposed", { can_confirm: false }, /no longer applies/],
  ])("shows the %s state in words without a form or an address", async (status, extra, words) => {
    api.ticket.mockResolvedValue(ticket({ id: 11, order_number: "LUMO-20001", status, undo_until: null, can_confirm: false, order_status: "shipped", ...extra }));
    site("/tickets/7");
    const card = await screen.findByRole("region", { name: "Your delivery address" });
    expect(card.textContent).toMatch(words);
    expect(within(card).queryByLabelText("Address line 1")).toBeNull();
    expect(card.textContent).not.toMatch(/\bAI\b/);
  });

  it("shows no card on a ticket without one", async () => {
    api.ticket.mockResolvedValue(ticket(null));
    site("/tickets/7");
    await screen.findByText("Change my address");
    expect(screen.queryByRole("region", { name: "Your delivery address" })).toBeNull();
  });
});
