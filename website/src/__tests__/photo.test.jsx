import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";
import Shell from "../Shell.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), tickets: vi.fn(), logout: vi.fn(), chatConfig: vi.fn(), chatSession: vi.fn(), chatSend: vi.fn(), chatPhoto: vi.fn(), chatHandoff: vi.fn(), createTicket: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };
const ASKED = { id: 21, role: "customer", body: "my glasses broke", photo_id: 9, created_at: "2027-01-01T10:00:00Z" };
const FOUND = { id: 22, role: "ai", body: "Thanks for the photo. I can see a crack on the left hinge. Tap Create a ticket and our team will confirm the next steps.", created_at: "2027-01-01T10:00:05Z" };
const ANSWERED = { session_id: 9, answered: true, offer_handoff: true, label: "Answered by our AI assistant", photo_consent: true, messages: [ASKED, FOUND] };
const jpg = (name = "crack.jpg") => new File(["x"], name, { type: "image/jpeg" });

/** Renders the shell (where the chat bubble lives) with the real auth provider and the mocked API. */
function site() {
  return render(<MemoryRouter><AuthProvider><Shell><p>page</p></Shell></AuthProvider></MemoryRouter>);
}

/** Opens the chat panel. */
async function openChat() {
  await userEvent.click(await screen.findByRole("button", { name: "Open chat" }));
}

beforeEach(() => {
  vi.resetAllMocks();
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  api.me.mockResolvedValue(CUSTOMER);
  api.tickets.mockResolvedValue([]);
  api.chatConfig.mockResolvedValue({ enabled: true, photo_check: true });
  api.chatSession.mockResolvedValue({ session_id: null, messages: [] });
});

describe("attaching a photo in the chat", () => {
  it("offers Attach photo only while photo checks are on", async () => {
    api.chatConfig.mockResolvedValue({ enabled: true });
    site();
    await openChat();
    expect(screen.queryByRole("button", { name: "Attach photo" })).toBeNull();
  });

  it("shows a thumbnail, needs the AI tick, shows 'Checking your photo…' and then the findings with Create a ticket", async () => {
    let finish;
    api.chatPhoto.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    site();
    await openChat();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), jpg());
    expect(screen.getByAltText("Your photo, ready to send").getAttribute("src")).toBe("blob:preview");
    const send = screen.getByRole("button", { name: "Send photo" });
    expect(send.disabled).toBe(true);
    await userEvent.click(screen.getByRole("checkbox", { name: "Let our AI look at this photo" }));
    expect(send.disabled).toBe(false);
    await userEvent.type(screen.getByRole("textbox", { name: "Your message" }), "my glasses broke");
    await userEvent.click(send);
    expect((await screen.findByRole("status")).textContent).toBe("Checking your photo…");
    expect(api.chatPhoto).toHaveBeenCalledWith(expect.any(File), "my glasses broke", null, true);
    finish(ANSWERED);
    expect(await screen.findByText(/I can see a crack on the left hinge/)).toBeTruthy();
    expect(screen.getByText("Answered by our AI assistant")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Create a ticket" })).toBeTruthy();
    expect(screen.queryByText(/Ticket #\d+ created/)).toBeNull();
    expect(screen.getAllByAltText("Your photo").some((i) => i.getAttribute("src") === "/api/portal/photos/9")).toBe(true);
  });

  it("shows a photo sent without words with no caption, while it is checking and afterwards", async () => {
    let finish;
    api.chatPhoto.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    site();
    await openChat();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), jpg());
    await userEvent.click(screen.getByRole("checkbox", { name: "Let our AI look at this photo" }));
    await userEvent.click(screen.getByRole("button", { name: "Send photo" }));
    await screen.findByRole("status");
    expect(screen.queryByText("Photo of my glasses")).toBeNull();
    expect(screen.getAllByAltText("Your photo").length).toBe(1);
    finish({ ...ANSWERED, messages: [{ ...ASKED, body: "" }, FOUND] });
    await screen.findByText(/I can see a crack/);
    expect(screen.queryByText("Photo of my glasses")).toBeNull();
    expect(screen.getAllByAltText("Your photo").length).toBe(1);
  });

  it("does not ask for the tick again in the same chat, and asks again in a fresh one", async () => {
    api.chatSession.mockResolvedValue({ session_id: 9, photo_consent: true, messages: [ASKED, FOUND] });
    api.chatPhoto.mockResolvedValue(ANSWERED);
    site();
    await openChat();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), jpg());
    expect(screen.queryByRole("checkbox", { name: "Let our AI look at this photo" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Send photo" }));
    await waitFor(() => expect(api.chatPhoto).toHaveBeenCalledWith(expect.any(File), "", 9, true));
  });

  it.each([
    ["a GIF", new File(["x"], "a.gif", { type: "image/gif" }), "Please choose a JPEG, PNG or WebP photo."],
    ["a photo over 5 MB", Object.defineProperty(jpg("big.jpg"), "size", { value: 6 * 1024 * 1024 }), "That photo is too large. Please choose one under 5 MB."],
  ])("refuses %s on the spot with a plain message", async (_name, file, line) => {
    site();
    await openChat();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), file, { applyAccept: false });
    expect((await screen.findByRole("alert")).textContent).toBe(line);
    expect(screen.queryByAltText("Your photo, ready to send")).toBeNull();
    expect(api.chatPhoto).not.toHaveBeenCalled();
  });

  it("lets the customer remove the photo before sending, and keeps what they typed if the send fails", async () => {
    api.chatPhoto.mockRejectedValue(Object.assign(new Error("Please wait for the answer to your last message."), { status: 409 }));
    site();
    await openChat();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), jpg());
    await userEvent.click(screen.getByRole("button", { name: "Remove photo" }));
    expect(screen.queryByAltText("Your photo, ready to send")).toBeNull();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), jpg());
    await userEvent.click(screen.getByRole("checkbox", { name: "Let our AI look at this photo" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Your message" }), "still broken");
    await userEvent.click(screen.getByRole("button", { name: "Send photo" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Please wait for the answer to your last message.");
    expect(screen.getByRole("textbox", { name: "Your message" }).value).toBe("still broken");
    expect(screen.getByAltText("Your photo, ready to send")).toBeTruthy();
  });

  it("never shows a ticket as created until Create a ticket is pressed, then shows the number and the link", async () => {
    api.chatPhoto.mockResolvedValue(ANSWERED);
    api.chatHandoff.mockResolvedValue({ ticket_id: 77, message: "Ticket #77 created – our team will reply by email and in your tickets.", my_tickets_path: "/tickets", ticket_path: "/tickets/77" });
    site();
    await openChat();
    await userEvent.upload(screen.getByLabelText("Choose a photo"), jpg());
    await userEvent.click(screen.getByRole("checkbox", { name: "Let our AI look at this photo" }));
    await userEvent.click(screen.getByRole("button", { name: "Send photo" }));
    await screen.findByText(/I can see a crack/);
    expect(screen.queryByText(/created/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Create a ticket" }));
    expect(await screen.findByText("Ticket #77 created – our team will reply by email and in your tickets.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "View ticket #77" }).getAttribute("href")).toBe("/tickets/77");
  });
});

describe("a photo on the raise-a-ticket form", () => {
  /** Renders the real site at the ticket form, signed in. */
  function form() {
    return render(<MemoryRouter initialEntries={["/tickets/new"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  }

  it("is offered only when photo checks are on", async () => {
    api.chatConfig.mockResolvedValue({ enabled: true });
    form();
    await screen.findByLabelText("Subject");
    expect(screen.queryByLabelText(/Photo of the damage/)).toBeNull();
  });

  it("needs the AI tick, then sends the photo with the ticket", async () => {
    api.createTicket.mockResolvedValue({ id: 31, subject: "Cracked hinge" });
    form();
    await userEvent.type(await screen.findByLabelText("Subject"), "Cracked hinge");
    await userEvent.type(screen.getByLabelText("Describe what's happening"), "The hinge on my glasses cracked.");
    await userEvent.upload(await screen.findByLabelText(/Photo of the damage/), jpg());
    await userEvent.click(screen.getByRole("button", { name: "Send ticket" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Let our AI look at this photo");
    expect(api.createTicket).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Let our AI look at this photo" }));
    await userEvent.click(screen.getByRole("button", { name: "Send ticket" }));
    await waitFor(() => expect(api.createTicket).toHaveBeenCalledWith(expect.objectContaining({ subject: "Cracked hinge", photo: expect.any(File), photoAllowAi: true })));
    expect(await screen.findByText("Ticket #31")).toBeTruthy();
  });
});

describe("the chat list after a photo", () => {
  it("scrolls to the end again once the photo has loaded and made the list taller", async () => {
    api.chatSession.mockResolvedValue({ session_id: 9, photo_consent: true, messages: [ASKED, FOUND] });
    site();
    await openChat();
    const list = screen.getByRole("log");
    let top = 0;
    Object.defineProperty(list, "scrollHeight", { configurable: true, value: 900 });
    Object.defineProperty(list, "scrollTop", { configurable: true, get: () => top, set: (v) => { top = v; } });
    fireEvent.load(screen.getAllByAltText("Your photo")[0]);
    expect(top).toBe(900);
  });
});
