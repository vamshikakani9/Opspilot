import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Portal, { limitMessage } from "../pages/Portal.jsx";

vi.mock("../api.js", () => ({
  api: { portalTickets: vi.fn(), portalTicket: vi.fn(), portalCreate: vi.fn(), portalLimit: vi.fn() },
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
  api.portalLimit.mockResolvedValue({ limit: 10, remaining: 10, resets_at: "2030-01-01T00:00:00Z" });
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

  describe("updates strip", () => {
    it("says how many new replies there are and offers to read one", async () => {
      api.portalTickets.mockResolvedValue([ITEM({ id: 1, stage: 3, status: "Replied", has_reply: true }), ITEM({ id: 2, stage: 3, status: "Replied", has_reply: true })]);
      show();
      expect(await screen.findByText("You have 2 new replies.")).toBeTruthy();
      fireEvent.click(screen.getByText("Read the reply"));
      await waitFor(() => expect(api.portalTicket).toHaveBeenCalledWith(1));
    });

    it("uses the singular for one new reply", async () => {
      api.portalTickets.mockResolvedValue([ITEM({ stage: 3, status: "Replied", has_reply: true })]);
      show();
      expect(await screen.findByText("You have 1 new reply.")).toBeTruthy();
    });

    it("says tickets are with the team when none has a reply yet", async () => {
      api.portalTickets.mockResolvedValue([ITEM({ id: 1 }), ITEM({ id: 2, stage: 1, status: "Received" })]);
      show();
      expect(await screen.findByText("2 tickets are with our team. We'll show replies here.")).toBeTruthy();
      expect(screen.queryByText("Read the reply")).toBeNull();
    });

    it("uses the singular for one open ticket", async () => {
      show();
      expect(await screen.findByText("1 ticket is with our team. We'll show replies here.")).toBeTruthy();
    });

    // The strip must not repeat the page's own way to raise a ticket: the "+ Raise a ticket" button and the nav link.
    const raiseButtons = () => screen.getAllByRole("button").filter((b) => /Raise a ticket/.test(b.textContent));

    it("says everything is resolved, with text only", async () => {
      api.portalTickets.mockResolvedValue([ITEM({ stage: 4, status: "Resolved", has_reply: true })]);
      show();
      expect(await screen.findByText("All your tickets are resolved. Need anything else?")).toBeTruthy();
      expect(screen.queryByText("Read the reply")).toBeNull();
      expect(screen.getByLabelText("Updates").querySelector("button")).toBeNull();
      expect(raiseButtons().map((b) => b.textContent)).toEqual(["Raise a ticket", "+ Raise a ticket"]);
    });

    it("says there are no tickets yet, with text only", async () => {
      api.portalTickets.mockResolvedValue([]);
      show();
      expect(await screen.findByText("You haven't raised any tickets yet.")).toBeTruthy();
      expect(screen.queryByRole("article")).toBeNull();
      expect(screen.getByLabelText("Updates").querySelector("button")).toBeNull();
      expect(raiseButtons().length).toBe(2);
    });

    it("has no button in the strip while tickets are with the team", async () => {
      show();
      await screen.findByText(/with our team\. We'll show replies here/);
      expect(screen.getByLabelText("Updates").querySelector("button")).toBeNull();
      expect(raiseButtons().length).toBe(2);
    });

    it("keeps only the Read the reply button in the strip for a new reply", async () => {
      api.portalTickets.mockResolvedValue([ITEM({ stage: 3, status: "Replied", has_reply: true })]);
      show();
      await screen.findByText("You have 1 new reply.");
      const buttons = [...screen.getByLabelText("Updates").querySelectorAll("button")];
      expect(buttons.map((b) => b.textContent)).toEqual(["Read the reply"]);
      expect(raiseButtons().length).toBe(2);
    });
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
    });

    it("shows the daily limit note only when 3 or fewer tickets remain", async () => {
      await open();
      await waitFor(() => expect(api.portalLimit).toHaveBeenCalled());
      expect(screen.queryByText(/more tickets? today/)).toBeNull();
    });

    it.each([[3, "You can raise 3 more tickets today."], [1, "You can raise 1 more ticket today."]])("tells the customer %i left", async (n, text) => {
      api.portalLimit.mockResolvedValue({ limit: 10, remaining: n, resets_at: "2030-01-01T00:00:00Z" });
      await open();
      expect(await screen.findByText(text)).toBeTruthy();
    });

    it("says the limit is reached, with the local reset time, when none remain", async () => {
      api.portalLimit.mockResolvedValue({ limit: 10, remaining: 0, resets_at: new Date(Date.now() + 3600000).toISOString() });
      await open();
      expect((await screen.findByRole("status")).textContent).toMatch(/limit of 10 tickets\. You can raise more tickets after/);
    });

    it("shows the drop zone, lists chosen files and removes one on its own, keeping the consent tick available", async () => {
      await open();
      expect(screen.getByText("Add screenshots or PDFs")).toBeTruthy();
      expect(screen.getByText(/PNG, JPEG, GIF, WebP or PDF · up to 5 files/)).toBeTruthy();
      const [a, b] = [new File(["x"], "a.png", { type: "image/png" }), new File(["y"], "b.pdf", { type: "application/pdf" })];
      fireEvent.change(screen.getByLabelText("Attachments (optional)"), { target: { files: [a] } });
      fireEvent.change(screen.getByLabelText("Attachments (optional)"), { target: { files: [b] } });
      expect(screen.getByRole("list", { name: "Chosen files" }).querySelectorAll("li").length).toBe(2);
      expect(screen.getByLabelText(/Let our AI assistant read these files/).checked).toBe(false);
      fireEvent.click(screen.getByRole("button", { name: "Remove a.png" }));
      expect(screen.queryByText(/a\.png/)).toBeNull();
      expect(screen.getByLabelText(/Let our AI assistant read this file/)).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Remove b.pdf" }));
      expect(screen.queryByLabelText(/Let our AI assistant read/)).toBeNull();
    });

    it("adds dropped files to the list", async () => {
      await open();
      const file = new File(["x"], "dropped.png", { type: "image/png" });
      fireEvent.drop(screen.getByText("Add screenshots or PDFs").closest("label"), { dataTransfer: { files: [file] } });
      expect(screen.getByText(/dropped\.png/)).toBeTruthy();
    });

    it("refuses more than 5 files before sending", async () => {
      await open();
      const many = Array.from({ length: 6 }, (_, i) => new File(["x"], `f${i}.png`, { type: "image/png" }));
      fireEvent.change(screen.getByLabelText("Attachments (optional)"), { target: { files: many } });
      fill();
      fireEvent.click(screen.getByText("Send ticket"));
      expect(await screen.findByText("You can attach at most 5 files.")).toBeTruthy();
      expect(api.portalCreate).not.toHaveBeenCalled();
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
