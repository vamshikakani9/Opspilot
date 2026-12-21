import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Portal, { limitMessage } from "../pages/Portal.jsx";

vi.mock("../api.js", () => ({
  api: { portalTickets: vi.fn(), portalTicket: vi.fn(), portalCreate: vi.fn() },
}));

const USER = { id: 9, username: "priya.cust", display_name: "Priya Raman", role: "customer" };
const iso = (minsAgo) => new Date(Date.now() - minsAgo * 60000).toISOString().replace("Z", "");
const ITEM = (over) => ({ id: 430, subject: "Charged twice", stage: 2, status: "With our team", team: "Billing team", has_reply: false,
  created_at: iso(120), updated_at: iso(20), ...over });
const DETAIL = (over) => ({ ...ITEM(), body: "We were charged twice for INV-1.", replies: [], attachments: [],
  timeline: [{ label: "Received", at: iso(120) }, { label: "With our team", at: iso(100) }, { label: "Replied", at: null }, { label: "Resolved", at: null }], ...over });

beforeEach(() => {
  vi.clearAllMocks();
  api.portalTickets.mockResolvedValue([ITEM()]);
  api.portalTicket.mockResolvedValue(DETAIL());
});

const show = () => render(<Portal user={USER} onSignOut={vi.fn()} />);

describe("Customer portal", () => {
  it("greets the customer by first name and lists their tickets with the team label and status", async () => {
    show();
    expect(await screen.findByText("Hello, Priya")).toBeTruthy();
    expect(screen.getByText("Charged twice")).toBeTruthy();
    expect(screen.getByText(/Billing team · updated/)).toBeTruthy();
    expect(screen.getByText("With our team")).toBeTruthy();
    expect(screen.getByText("Customer")).toBeTruthy();
  });

  it("says so when there are no tickets or replies, and offers the reply only when one exists", async () => {
    api.portalTickets.mockResolvedValue([]);
    const { unmount } = show();
    expect(await screen.findByText(/You haven't raised a ticket yet/)).toBeTruthy();
    expect(screen.queryByText("Read the reply")).toBeNull();
    unmount();
    api.portalTickets.mockResolvedValue([ITEM({ stage: 4, status: "Resolved", has_reply: true })]);
    show();
    expect(await screen.findByText("You have 1 ticket with a reply from our team.")).toBeTruthy();
    fireEvent.click(screen.getByText("Read the reply"));
    await waitFor(() => expect(api.portalTicket).toHaveBeenCalledWith(430));
  });

  it("opens a ticket: status, timeline, the message, replies a person approved, files, and no reply box", async () => {
    api.portalTicket.mockResolvedValue(DETAIL({ stage: 4, status: "Resolved", replies: [{ text: "Refunded.\n\nBest regards", sent_at: iso(5) }],
      attachments: [{ id: 3, filename: "shot.png", kind: "image", size_bytes: 2048 }],
      timeline: [{ label: "Received", at: iso(120) }, { label: "With our team", at: iso(100) }, { label: "Replied", at: iso(5) }, { label: "Resolved", at: iso(5) }] }));
    show();
    fireEvent.click(await screen.findByText("View ticket"));
    expect(await screen.findByText("We were charged twice for INV-1.")).toBeTruthy();
    expect(screen.getByText(/Refunded\./)).toBeTruthy();
    expect(screen.getByText(/Support · Billing team/)).toBeTruthy();
    expect(screen.getByRole("list", { name: "Ticket progress" }).querySelectorAll("li.done").length).toBe(4);
    expect(screen.getByRole("link", { name: "shot.png" }).getAttribute("href")).toBe("/api/portal/attachments/3");
    expect(screen.queryByPlaceholderText(/Add more details/)).toBeNull();
    expect(screen.queryByText(/reviewing your ticket/)).toBeNull();
  });

  it("tells a customer whose ticket has no reply yet that the team is reviewing it", async () => {
    show();
    fireEvent.click(await screen.findByText("View ticket"));
    expect(await screen.findByText(/Our team is reviewing your ticket/)).toBeTruthy();
  });

  describe("raising a ticket", () => {
    const open = async () => {
      show();
      fireEvent.click(await screen.findByRole("button", { name: "Raise a ticket", hidden: false }));
    };
    const fill = (subject = "Charged twice", body = "I was charged twice for INV-1.") => {
      fireEvent.change(screen.getByLabelText("Subject"), { target: { value: subject } });
      fireEvent.change(screen.getByLabelText("What happened?"), { target: { value: body } });
    };

    it("checks the subject and the message before sending anything", async () => {
      await open();
      fireEvent.click(screen.getByText("Send ticket"));
      expect(await screen.findByText("Add a short subject so we can find your ticket later.")).toBeTruthy();
      fill("Help", "short");
      fireEvent.click(screen.getByText("Send ticket"));
      expect(await screen.findByText(/at least 10 characters/)).toBeTruthy();
      expect(api.portalCreate).not.toHaveBeenCalled();
    });

    it("shows a live character count and the 10-a-day note", async () => {
      await open();
      fill("Help", "twelve chars");
      expect(screen.getByText("12 / 4000")).toBeTruthy();
      expect(screen.getByText("You can raise up to 10 tickets a day.")).toBeTruthy();
    });

    it("offers the AI-reading tick only once files are chosen, unticked, and sends the choice with the files", async () => {
      api.portalCreate.mockResolvedValue(DETAIL({ id: 431, stage: 1, status: "Received" }));
      api.portalTicket.mockResolvedValue(DETAIL({ id: 431, stage: 1, status: "Received" }));
      await open();
      expect(screen.queryByLabelText(/Let our AI assistant read/)).toBeNull();
      const file = new File(["x"], "shot.png", { type: "image/png" });
      fireEvent.change(screen.getByLabelText("Attachments (optional)"), { target: { files: [file] } });
      const tick = screen.getByLabelText(/Let our AI assistant read this file/);
      expect(tick.checked).toBe(false);
      fill();
      fireEvent.click(screen.getByText("Send ticket"));
      await waitFor(() => expect(api.portalCreate).toHaveBeenCalled());
      const form = api.portalCreate.mock.calls[0][0];
      expect(form.get("allow_ai")).toBe("false");
      expect(form.getAll("files")).toEqual([file]);
      expect(form.get("subject")).toBe("Charged twice");
      expect(await screen.findByText(/Ticket #431 received/)).toBeTruthy();
    });

    it("shows the reset time in local time when the daily limit is reached, and keeps the text", async () => {
      const reset = new Date(Date.now() + 3 * 3600000).toISOString();
      api.portalCreate.mockRejectedValue(Object.assign(new Error("You've reached today's limit of 10 tickets."), { status: 429, resetsAt: reset }));
      await open();
      fill();
      fireEvent.click(screen.getByText("Send ticket"));
      const alert = await screen.findByRole("alert");
      expect(alert.textContent).toMatch(/limit of 10 tickets\. You can raise more tickets after \d{1,2}:\d{2}\s?(AM|PM)?/i);
      expect(screen.getByLabelText("Subject").value).toBe("Charged twice");
    });

    it("shows other server messages as they are", async () => {
      api.portalCreate.mockRejectedValue(new Error("Unsupported file. Attach a PNG, JPEG, GIF or WebP image, or a PDF."));
      await open();
      fill();
      fireEvent.click(screen.getByText("Send ticket"));
      expect(await screen.findByText(/Unsupported file/)).toBeTruthy();
    });
  });

  it("writes the reset time in the browser's local time, with 'tomorrow' when it is another day", () => {
    const soon = new Date(Date.now() + 60000).toISOString();
    const later = new Date(Date.now() + 40 * 3600000).toISOString();
    expect(limitMessage(soon)).toMatch(/after \d{1,2}:\d{2}\s?(AM|PM)?\.$/i);
    expect(limitMessage(later)).toMatch(/ tomorrow\.$/);
    expect(limitMessage(undefined)).toMatch(/try again tomorrow/);
    const exact = new Date("2030-01-01T00:00:00Z");
    expect(limitMessage(exact.toISOString())).toContain(exact.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
  });

  it("signs out through the callback", async () => {
    const out = vi.fn();
    render(<Portal user={USER} onSignOut={out} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(out).toHaveBeenCalled();
  });
});
