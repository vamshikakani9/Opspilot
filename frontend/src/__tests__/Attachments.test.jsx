import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Tickets from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: {
    health: vi.fn(), backlogStatus: vi.fn(), startBacklog: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), createTicket: vi.fn(), triage: vi.fn(),
    draft: vi.fn(), approve: vi.fn(), reject: vi.fn(), regenerate: vi.fn(), updateTicket: vi.fn(),
    addAttachment: vi.fn(), deleteAttachment: vi.fn(), autoTriage: vi.fn(),
  },
}));

const T1 = { id: 1, subject: "Refund please", customer_email: "ann@x.com", created_at: "2026-01-01T00:00:00", status: "new", priority: null, category: null, sentiment: null, body: "I want my money back" };
const IDLE = { running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [], started_at: null, finished_at: null };
const att = (over) => ({ id: 1, ticket_id: 1, filename: "error.png", kind: "image", media_type: "image/png", size_bytes: 2048, allow_ai: true, has_text: 0, ...over });
const detail = (attachments = []) => ({ ...T1, replies: [], attachments });
const png = () => new File(["x"], "shot.png", { type: "image/png" });
const pdf = () => new File(["x"], "invoice.pdf", { type: "application/pdf" });

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.tickets.mockResolvedValue([T1]);
  api.ticket.mockResolvedValue(detail());
  api.steps.mockResolvedValue([]);
  api.backlogStatus.mockResolvedValue(IDLE);
  api.health.mockResolvedValue({ database: true, anthropic_key: true, auto_triage: true });
});

// Opens the first ticket's page.
const open = async () => {
  fireEvent.click(await screen.findByText("Refund please"));
  await screen.findByText("Attachments");
};
// Chooses files in the file input of the page or form.
const choose = (...files) => fireEvent.change(screen.getByLabelText(/Attach screenshots or PDFs/), { target: { files } });

describe("Attachments on a ticket", () => {
  it("says when there are none", async () => {
    // An empty list is explained rather than blank.
    render(<Tickets reviewer="Sam" />);
    await open();
    expect(screen.getByText("No attachments.")).toBeTruthy();
  });

  it("lists each file with its size and whether Claude can read it", async () => {
    // Shared, not shared and unreadable-scan files are told apart, and images show a thumbnail.
    api.ticket.mockResolvedValue(detail([
      att({ id: 1, filename: "error.png" }),
      att({ id: 2, filename: "private.png", allow_ai: false }),
      att({ id: 3, filename: "scan.pdf", kind: "pdf", media_type: "application/pdf", has_text: 0 }),
      att({ id: 4, filename: "invoice.pdf", kind: "pdf", media_type: "application/pdf", has_text: 1, size_bytes: 10240 }),
    ]));
    render(<Tickets reviewer="Sam" />);
    await open();
    const rows = within(document.querySelector(".attachments")).getAllByRole("listitem").map((li) => li.textContent);
    expect(rows[0]).toContain("error.png");
    expect(rows[0]).toContain("2 KB · Claude can read this");
    expect(rows[1]).toContain("Not shared with Claude");
    expect(rows[2]).toContain("Claude cannot read it (no text, looks like a scan)");
    expect(rows[3]).toContain("PDF · 10 KB · Claude can read this");
    expect(screen.getByAltText("error.png").getAttribute("src")).toBe("/api/attachments/1");
    expect(screen.queryByAltText("invoice.pdf")).toBeNull();
    expect(screen.getByText("invoice.pdf").getAttribute("href")).toBe("/api/attachments/4");
  });

  it("asks before Claude may read a file and warns that images are not masked", async () => {
    // The box starts unticked, and the text changes with the choice.
    render(<Tickets reviewer="Sam" />);
    await open();
    choose(png());
    expect(screen.getByLabelText("Let Claude read this file").checked).toBe(false);
    expect(screen.getByText(/Not shared with Claude: only people can open the file/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Let Claude read this file"));
    expect(screen.getByText(/Images are sent to Claude as they are, so personal data in a screenshot is not masked/)).toBeTruthy();
  });

  it("adds a file without the tick by default and reloads the ticket", async () => {
    // The default is private: allow_ai false.
    api.addAttachment.mockResolvedValue(att());
    render(<Tickets reviewer="Sam" />);
    await open();
    const before = api.ticket.mock.calls.length;
    const file = png();
    choose(file);
    fireEvent.click(screen.getByText("Add"));
    await waitFor(() => expect(api.addAttachment).toHaveBeenCalledWith(1, file, "Sam", false));
    await waitFor(() => expect(api.ticket.mock.calls.length).toBeGreaterThan(before));
  });

  it("sends the tick when the box is ticked", async () => {
    // Consent travels with the upload.
    api.addAttachment.mockResolvedValue(att());
    render(<Tickets reviewer="Sam" />);
    await open();
    const file = pdf();
    choose(file);
    fireEvent.click(screen.getByLabelText("Let Claude read this file"));
    fireEvent.click(screen.getByText("Add"));
    await waitFor(() => expect(api.addAttachment).toHaveBeenCalledWith(1, file, "Sam", true));
  });

  it("needs a reviewer name", async () => {
    // Adding and removing are audited, so both are disabled without a name.
    api.ticket.mockResolvedValue(detail([att()]));
    render(<Tickets reviewer="" />);
    await open();
    choose(png());
    expect(screen.getByText("Add").disabled).toBe(true);
    expect(screen.getByText(/Enter your reviewer name \(bottom left\) to attach files/)).toBeTruthy();
    expect(screen.getByLabelText("Remove error.png").disabled).toBe(true);
  });

  it("shows the server's reason when a file is refused", async () => {
    // For example an unsupported type or the limit of five files.
    api.addAttachment.mockRejectedValue(new Error("Unsupported file. Attach a PNG, JPEG, GIF or WebP image, or a PDF."));
    render(<Tickets reviewer="Sam" />);
    await open();
    choose(png());
    fireEvent.click(screen.getByText("Add"));
    expect((await screen.findByRole("alert")).textContent).toBe("shot.png: Unsupported file. Attach a PNG, JPEG, GIF or WebP image, or a PDF.");
  });

  it("tells the person when Claude cannot read a PDF they ticked", async () => {
    // A scan has no text layer; the upload works but a note explains.
    api.addAttachment.mockResolvedValue(att({ kind: "pdf", warning: "This PDF has no text layer (it looks like a scan), so Claude cannot read it." }));
    render(<Tickets reviewer="Sam" />);
    await open();
    choose(pdf());
    fireEvent.click(screen.getByLabelText("Let Claude read this file"));
    fireEvent.click(screen.getByText("Add"));
    expect((await screen.findByRole("status")).textContent).toMatch(/invoice\.pdf: This PDF has no text layer/);
  });

  it("removes a file after confirmation only", async () => {
    // Cancel keeps it; OK deletes it with the reviewer's name.
    api.ticket.mockResolvedValue(detail([att({ id: 7 })]));
    api.deleteAttachment.mockResolvedValue({ deleted: 7 });
    render(<Tickets reviewer="Sam" />);
    await open();
    vi.spyOn(window, "confirm").mockReturnValueOnce(false);
    fireEvent.click(screen.getByLabelText("Remove error.png"));
    expect(api.deleteAttachment).not.toHaveBeenCalled();
    vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    fireEvent.click(screen.getByLabelText("Remove error.png"));
    await waitFor(() => expect(api.deleteAttachment).toHaveBeenCalledWith(7, "Sam"));
  });

  it("shows the attachment steps in the agent steps", async () => {
    // Who added a file, and when Claude was sent files, are visible to the reviewer.
    const step = (id, action, outcome, actor = "agent") => ({ id, actor, action, detail: "", outcome, created_at: "2026-01-01T00:00:00" });
    api.steps.mockResolvedValue([
      step(1, "attachment_added", "Claude may read this file.", "Sam"),
      step(2, "attachments_sent", "Sent to Claude: 1 image(s) as they are"),
      step(3, "attachment_deleted", "", "Sam"),
    ]);
    render(<Tickets reviewer="Sam" />);
    await open();
    expect(await screen.findByText("Attachment added")).toBeTruthy();
    expect(screen.getByText("by Sam: Claude may read this file.")).toBeTruthy();
    expect(screen.getByText("Attachments read by Claude")).toBeTruthy();
    expect(screen.getByText("Sent to Claude: 1 image(s) as they are")).toBeTruthy();
    expect(screen.getByText("Attachment removed")).toBeTruthy();
  });
});

describe("New ticket with attachments", () => {
  // Fills the new ticket form.
  const fill = async () => {
    fireEvent.click(await screen.findByText("+ New ticket"));
    fireEvent.change(screen.getByPlaceholderText("Customer email"), { target: { value: "new@x.com" } });
    fireEvent.change(screen.getByPlaceholderText("Subject"), { target: { value: "Help" } });
    fireEvent.change(screen.getByPlaceholderText("Describe the issue"), { target: { value: "It broke" } });
  };

  it("creates the ticket without triage, attaches the files, then starts triage and opens it", async () => {
    // Order matters: Claude must see the files it may read, so triage starts only after they are stored.
    const order = [];
    api.createTicket.mockImplementation(async () => { order.push("create"); return { id: 9 }; });
    api.addAttachment.mockImplementation(async () => { order.push("attach"); return att(); });
    api.autoTriage.mockImplementation(async () => { order.push("triage"); return { queued: true }; });
    render(<Tickets reviewer="Sam" />);
    await fill();
    const [a, b] = [png(), pdf()];
    choose(a, b);
    fireEvent.click(screen.getByLabelText("Let Claude read these files"));
    fireEvent.click(screen.getByText("Create"));
    await waitFor(() => expect(api.ticket).toHaveBeenCalledWith(9));
    expect(api.createTicket).toHaveBeenCalledWith({ customer_email: "new@x.com", subject: "Help", body: "It broke" }, { defer: true });
    expect(api.addAttachment.mock.calls).toEqual([[9, a, "Sam", true], [9, b, "Sam", true]]);
    expect(order).toEqual(["create", "attach", "attach", "triage"]);
  });

  it("does not defer or start triage itself when there are no files", async () => {
    // The ordinary path is unchanged.
    api.createTicket.mockResolvedValue({ id: 9 });
    render(<Tickets reviewer="Sam" />);
    await fill();
    fireEvent.click(screen.getByText("Create"));
    await waitFor(() => expect(api.ticket).toHaveBeenCalledWith(9));
    expect(api.createTicket.mock.calls[0][1]).toEqual({ defer: false });
    expect(api.autoTriage).not.toHaveBeenCalled();
    expect(api.addAttachment).not.toHaveBeenCalled();
  });

  it("will not create with files until a reviewer name is entered", async () => {
    // Attaching is audited, so a name is needed.
    render(<Tickets reviewer="" />);
    await fill();
    choose(png());
    expect(screen.getByText("Create").disabled).toBe(true);
    expect(screen.getByText(/Enter your reviewer name \(bottom left\) to attach files/)).toBeTruthy();
  });

  it("keeps the ticket and offers to open it when a file could not be attached", async () => {
    // The ticket exists and is triaged; the person is told which file failed and can open the ticket.
    api.createTicket.mockResolvedValue({ id: 9 });
    api.addAttachment.mockRejectedValue(new Error("The file is too large (6 MB). The limit for an image is 5 MB."));
    api.autoTriage.mockResolvedValue({ queued: true });
    render(<Tickets reviewer="Sam" />);
    await fill();
    choose(png());
    fireEvent.click(screen.getByText("Create"));
    expect((await screen.findByText(/Ticket #9 was created, but shot\.png: The file is too large/)).textContent).toMatch(/5 MB/);
    expect(api.autoTriage).toHaveBeenCalledWith(9);
    fireEvent.click(screen.getByText("Open ticket #9"));
    await waitFor(() => expect(api.ticket).toHaveBeenCalledWith(9));
  });
});
