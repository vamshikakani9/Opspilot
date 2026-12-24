import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), tickets: vi.fn(), logout: vi.fn(), orders: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };
const base = { items: "Lumo Glasses", carrier: "DHL", tracking_number: "TRK1", estimated_delivery: "2027-01-05", can_change_address: false, address_undo: null };

/** Renders the Orders page with the real auth provider and the mocked API. */
function orders() {
  return render(<MemoryRouter initialEntries={["/orders"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

beforeEach(() => {
  vi.resetAllMocks();
  api.me.mockResolvedValue(CUSTOMER);
  api.tickets.mockResolvedValue([]);
  api.logout.mockResolvedValue({});
});

describe("the warranty line on the Orders page", () => {
  it("shows Warranty until on a delivered order, worked out by the server", async () => {
    api.orders.mockResolvedValue([{ ...base, order_number: "LUMO-20001", status: "delivered", delivered_at: "2027-01-02T10:00:00Z", warranty_until: "2028-01-02" }]);
    orders();
    const dt = await screen.findByText("Warranty until");
    expect(dt.tagName).toBe("DT");
    expect(dt.nextSibling.textContent).toMatch(/2028/);
  });

  it("shows no warranty line on an order that is not delivered yet", async () => {
    api.orders.mockResolvedValue([{ ...base, order_number: "LUMO-20002", status: "shipped", delivered_at: null, warranty_until: null }]);
    orders();
    await screen.findByText("LUMO-20002");
    expect(screen.queryByText("Warranty until")).toBeNull();
  });

  it("shows one line per delivered order, with no AI wording in the order cards", async () => {
    api.orders.mockResolvedValue([
      { ...base, order_number: "LUMO-20003", status: "delivered", delivered_at: "2027-01-02T10:00:00Z", warranty_until: "2028-01-02" },
      { ...base, order_number: "LUMO-20004", status: "delivered", delivered_at: "2027-03-05T10:00:00Z", warranty_until: "2028-03-05" },
    ]);
    orders();
    expect(await screen.findAllByText("Warranty until")).toHaveLength(2);
    expect(screen.getAllByText("Warranty until")[0].closest("li").textContent).not.toMatch(/claude|\bAI\b/i);
  });
});
