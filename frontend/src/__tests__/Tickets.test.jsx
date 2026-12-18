import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Tickets from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: {
    tickets: vi.fn(), ticket: vi.fn(), createTicket: vi.fn(), triage: vi.fn(),
    draft: vi.fn(), approve: vi.fn(), reject: vi.fn(),
  },
}));

const T1 = { id: 1, subject: "Refund please", customer_email: "ann@x.com", created_at: "2026-01-01T00:00:00", status: "new", priority: null, category: null };
const T2 = { id: 2, subject: "Login broken", customer_email: "bob@x.com", created_at: "2026-01-02T00:00:00", status: "triaged", priority: "high", category: "account" };
const detail = (replies = []) => ({ ...T1, body: "I want my money back", replies });
const PENDING = { id: 5, status: "pending", draft: "Hello Ann", reviewer: null };

beforeEach(() => {
  api.tickets.mockResolvedValue([T1, T2]);
  api.ticket.mockResolvedValue(detail([PENDING]));
});

const open = async (title = "Refund please") => {
  fireEvent.click(await screen.findByText(title));
  await screen.findByText("Replies");
};

describe("Tickets page", () => {
  it("lists tickets with their labels", async () => {
    render(<Tickets reviewer="" />);
    expect(await screen.findByText("Refund please")).toBeTruthy();
    expect(screen.getByText("Login broken")).toBeTruthy();
    expect(screen.getByText("high")).toBeTruthy();
    expect(screen.getByText("account")).toBeTruthy();
  });

  it("shows an empty state and server errors", async () => {
    api.tickets.mockResolvedValueOnce([]);
    const { unmount } = render(<Tickets reviewer="" />);
    expect(await screen.findByText("No tickets match.")).toBeTruthy();
    unmount();
    api.tickets.mockRejectedValue(new Error("The database is unavailable."));
    render(<Tickets reviewer="" />);
    expect(await screen.findByText("The database is unavailable.")).toBeTruthy();
  });

  it("passes the search text and status filter to the API", async () => {
    render(<Tickets reviewer="" />);
    await screen.findByText("Refund please");
    fireEvent.change(screen.getByPlaceholderText("Search tickets"), { target: { value: "login" } });
    await waitFor(() => expect(api.tickets).toHaveBeenLastCalledWith({ status: "", q: "login" }));
    fireEvent.change(screen.getByDisplayValue("All statuses"), { target: { value: "triaged" } });
    await waitFor(() => expect(api.tickets).toHaveBeenLastCalledWith({ status: "triaged", q: "login" }));
  });

  it("opens a ticket and shows the pending draft in an editable box", async () => {
    render(<Tickets reviewer="" />);
    await open();
    expect(api.ticket).toHaveBeenCalledWith(1);
    expect(screen.getByText("I want my money back")).toBeTruthy();
    expect(screen.getByDisplayValue("Hello Ann")).toBeTruthy();
  });

  it("blocks approve and reject until a reviewer name is set", async () => {
    render(<Tickets reviewer="" />);
    await open();
    expect(screen.getByText("Approve & send").disabled).toBe(true);
    expect(screen.getByText("Reject").disabled).toBe(true);
    expect(screen.getByText(/Enter your reviewer name/)).toBeTruthy();
  });

  it("approves with the reviewer name and sends the human's edit", async () => {
    api.approve.mockResolvedValue({ status: "sent" });
    render(<Tickets reviewer="Sam" />);
    await open();
    fireEvent.change(screen.getByDisplayValue("Hello Ann"), { target: { value: "Hello Ann, refund approved" } });
    fireEvent.click(screen.getByText("Approve & send"));
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(5, "Sam", "Hello Ann, refund approved"));
  });

  it("sends null when the draft was not edited", async () => {
    api.approve.mockResolvedValue({ status: "sent" });
    render(<Tickets reviewer="Sam" />);
    await open();
    fireEvent.click(screen.getByText("Approve & send"));
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(5, "Sam", null));
  });

  it("rejects with the reviewer name", async () => {
    api.reject.mockResolvedValue({ status: "rejected" });
    render(<Tickets reviewer="Sam" />);
    await open();
    fireEvent.click(screen.getByText("Reject"));
    await waitFor(() => expect(api.reject).toHaveBeenCalledWith(5, "Sam"));
  });

  it("shows an API failure from approve without losing the draft", async () => {
    api.approve.mockRejectedValue(new Error("delivery failed: smtp down"));
    render(<Tickets reviewer="Sam" />);
    await open();
    fireEvent.click(screen.getByText("Approve & send"));
    expect(await screen.findByText("delivery failed: smtp down")).toBeTruthy();
    expect(screen.getByDisplayValue("Hello Ann")).toBeTruthy();
  });

  it("shows decided replies read-only with the reviewer", async () => {
    api.ticket.mockResolvedValue(detail([{ id: 6, status: "sent", draft: "Sent text", reviewer: "Pat" }]));
    render(<Tickets reviewer="Sam" />);
    await open();
    expect(screen.getByText("Sent text")).toBeTruthy();
    expect(screen.getByText(/by Pat/)).toBeTruthy();
    expect(screen.queryByText("Approve & send")).toBeNull();
  });

  it("runs triage and draft, with the buttons disabled while busy", async () => {
    let finish;
    api.triage.mockReturnValue(new Promise((r) => { finish = r; }));
    api.draft.mockResolvedValue({ reply_id: 9 });
    render(<Tickets reviewer="Sam" />);
    await open();
    fireEvent.click(screen.getByText("Triage"));
    expect((await screen.findByText("Triaging…")).disabled).toBe(true);
    expect(screen.getByText("Draft reply").disabled).toBe(true);
    finish({ category: "billing" });
    await waitFor(() => expect(screen.getByText("Triage").disabled).toBe(false));
    fireEvent.click(screen.getByText("Draft reply"));
    await waitFor(() => expect(api.draft).toHaveBeenCalledWith(1));
  });

  it("shows Claude errors from triage", async () => {
    api.triage.mockRejectedValue(new Error("Claude is not configured: set ANTHROPIC_API_KEY"));
    render(<Tickets reviewer="Sam" />);
    await open();
    fireEvent.click(screen.getByText("Triage"));
    expect(await screen.findByText(/Claude is not configured/)).toBeTruthy();
  });

  it("creates a ticket from the form and opens it", async () => {
    api.createTicket.mockResolvedValue({ id: 1 });
    render(<Tickets reviewer="" />);
    fireEvent.click(await screen.findByText("+ New ticket"));
    fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "new@x.com" } });
    fireEvent.change(screen.getByPlaceholderText("Subject"), { target: { value: "Help" } });
    fireEvent.change(screen.getByPlaceholderText("Describe the issue"), { target: { value: "It broke" } });
    fireEvent.click(screen.getByText("Create"));
    await waitFor(() => expect(api.createTicket).toHaveBeenCalledWith(
      { customer_email: "new@x.com", subject: "Help", body: "It broke" }));
    await waitFor(() => expect(api.ticket).toHaveBeenCalledWith(1));
  });

  it("keeps the form open and shows the message when creation fails", async () => {
    api.createTicket.mockRejectedValue(new Error("customer_email: String should match pattern"));
    render(<Tickets reviewer="" />);
    fireEvent.click(await screen.findByText("+ New ticket"));
    fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "bad@x.co" } });
    fireEvent.change(screen.getByPlaceholderText("Subject"), { target: { value: "s" } });
    fireEvent.change(screen.getByPlaceholderText("Describe the issue"), { target: { value: "b" } });
    fireEvent.click(screen.getByText("Create"));
    expect(await screen.findByText(/String should match pattern/)).toBeTruthy();
    expect(screen.getByPlaceholderText("Subject").value).toBe("s");
  });
});
