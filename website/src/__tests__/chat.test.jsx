import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import { AuthProvider } from "../auth.jsx";
import Shell from "../Shell.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), tickets: vi.fn(), logout: vi.fn(), chatConfig: vi.fn(), chatSession: vi.fn(), chatSend: vi.fn(), chatHandoff: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };
const ANSWER = { id: 12, role: "ai", body: "The desk is open on weekdays, 9am to 5pm.", created_at: "2027-01-01T10:00:00Z" };
const ASKED = { id: 11, role: "customer", body: "When is the desk open?", created_at: "2027-01-01T10:00:00Z" };
const SAFE = { id: 14, role: "system", body: "Our team can sort this out for you. Tap Create a ticket and we'll take it from here.", created_at: "2027-01-01T10:01:00Z" };

/** Builds an error like the real client's, with an HTTP status and a customer-safe message. */
function fail(status, message) {
  return Object.assign(new Error(message), { status });
}

/** Renders a page inside the shell with the real auth provider and the mocked API. */
function site() {
  return render(<MemoryRouter><AuthProvider><Shell><p>page</p></Shell></AuthProvider></MemoryRouter>);
}

/** Opens the chat panel and returns the message box. */
async function openChat() {
  await userEvent.click(await screen.findByRole("button", { name: "Open chat" }));
  return screen.getByRole("textbox", { name: "Your message" });
}

beforeEach(() => {
  vi.resetAllMocks();
  api.me.mockResolvedValue(CUSTOMER);
  api.tickets.mockResolvedValue([]);
  api.chatConfig.mockResolvedValue({ enabled: true });
  api.chatSession.mockResolvedValue({ session_id: null, messages: [] });
});

describe("when the chat bubble is shown", () => {
  it("draws nothing while live chat is switched off", async () => {
    api.chatConfig.mockResolvedValue({ enabled: false });
    site();
    await waitFor(() => expect(api.chatConfig).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Open chat" })).toBeNull();
  });

  it("draws nothing for a signed-out visitor and does not even ask whether chat is on", async () => {
    api.me.mockRejectedValue(new Error("no"));
    site();
    await screen.findByRole("link", { name: "Sign in" });
    expect(screen.queryByRole("button", { name: "Open chat" })).toBeNull();
    expect(api.chatConfig).not.toHaveBeenCalled();
  });

  it("draws nothing when the setting cannot be read", async () => {
    api.chatConfig.mockRejectedValue(fail(500, "x"));
    site();
    await waitFor(() => expect(api.chatConfig).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Open chat" })).toBeNull();
  });

  it("shows the round button for a signed-in customer when chat is on, and opens a panel headed Lumo Support", async () => {
    site();
    await openChat();
    expect(screen.getByRole("dialog", { name: "Lumo Support chat" })).toBeTruthy();
    expect(screen.getByText("Lumo Support")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send" })).toBeTruthy();
  });

  it("picks an earlier conversation up when the panel opens", async () => {
    api.chatSession.mockResolvedValue({ session_id: 9, messages: [ASKED, ANSWER] });
    site();
    await openChat();
    expect(await screen.findByText(ANSWER.body)).toBeTruthy();
    expect(screen.getByText(ASKED.body)).toBeTruthy();
  });
});

describe("sending a message", () => {
  it("shows the customer's message and a typing line while waiting, then the answer with the small AI line", async () => {
    let answer;
    api.chatSend.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    site();
    const box = await openChat();
    await userEvent.type(box, "When is the desk open?{enter}");
    expect(api.chatSend).toHaveBeenCalledWith("When is the desk open?", null);
    expect(screen.getByText("When is the desk open?")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Lumo is typing…");
    answer({ session_id: 9, answered: true, offer_handoff: false, label: "Answered by our AI assistant", messages: [ASKED, ANSWER] });
    expect(await screen.findByText(ANSWER.body)).toBeTruthy();
    expect(screen.queryByText("Lumo is typing…")).toBeNull();
    expect(screen.getAllByText("Answered by our AI assistant")).toHaveLength(1);
    expect(screen.getAllByText("When is the desk open?")).toHaveLength(1);
    expect(box.value).toBe("");
  });

  it("puts customer messages on the right and answers on the left", async () => {
    api.chatSend.mockResolvedValue({ session_id: 9, answered: true, offer_handoff: false, messages: [ASKED, ANSWER] });
    site();
    await userEvent.type(await openChat(), "When is the desk open?{enter}");
    expect((await screen.findByText(ANSWER.body)).closest(".chat-msg").className).toContain("chat-theirs");
    expect(screen.getByText(ASKED.body).closest(".chat-msg").className).toContain("chat-mine");
  });

  it("keeps the next message in the same chat", async () => {
    api.chatSend.mockResolvedValue({ session_id: 9, answered: true, offer_handoff: false, messages: [ASKED, ANSWER] });
    site();
    const box = await openChat();
    await userEvent.type(box, "When is the desk open?{enter}");
    await screen.findByText(ANSWER.body);
    await userEvent.type(box, "And Sundays?{enter}");
    expect(api.chatSend).toHaveBeenLastCalledWith("And Sundays?", 9);
  });

  it("does not send an empty message", async () => {
    site();
    const box = await openChat();
    expect(screen.getByRole("button", { name: "Send" }).disabled).toBe(true);
    await userEvent.type(box, "   {enter}");
    expect(api.chatSend).not.toHaveBeenCalled();
  });
});

describe("creating a ticket from the chat", () => {
  it("offers the button after a hand-over reply and shows the ticket number, the promise and the link, then closes the input", async () => {
    api.chatSend.mockResolvedValue({ session_id: 9, answered: false, offer_handoff: true, label: null, messages: [ASKED, SAFE] });
    api.chatHandoff.mockResolvedValue({ ticket_id: 321, message: "Ticket #321 created – our team will reply by email and in your tickets.", my_tickets_path: "/tickets", ticket_path: "/tickets/321" });
    site();
    await userEvent.type(await openChat(), "When is the desk open?{enter}");
    expect(await screen.findByText(SAFE.body)).toBeTruthy();
    expect(screen.queryByText("Answered by our AI assistant")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Create a ticket" }));
    expect(api.chatHandoff).toHaveBeenCalledWith(9);
    expect(await screen.findByText("Ticket #321 created – our team will reply by email and in your tickets.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "View ticket #321" }).getAttribute("href")).toBe("/tickets/321");
    expect(screen.queryByRole("button", { name: "Create a ticket" })).toBeNull();
    expect(screen.queryByText(/talk to our team/i)).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Your message" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
  });

  it("offers a small Create a ticket link any time after the first message", async () => {
    api.chatSend.mockResolvedValue({ session_id: 9, answered: true, offer_handoff: false, messages: [ASKED, ANSWER] });
    api.chatHandoff.mockResolvedValue({ ticket_id: 322, message: "Ticket #322 created – our team will reply by email and in your tickets.", my_tickets_path: "/tickets", ticket_path: "/tickets/322" });
    site();
    await openChat();
    expect(screen.queryByRole("button", { name: "Create a ticket" })).toBeNull();
    await userEvent.type(screen.getByRole("textbox", { name: "Your message" }), "When is the desk open?{enter}");
    await screen.findByText(ANSWER.body);
    await userEvent.click(screen.getByRole("button", { name: "Create a ticket" }));
    expect(await screen.findByText(/Ticket #322 created/)).toBeTruthy();
  });

  it("says plainly when the ticket limit is reached and keeps the chat open", async () => {
    api.chatSession.mockResolvedValue({ session_id: 9, messages: [ASKED, SAFE] });
    api.chatHandoff.mockRejectedValue(fail(429, "You've reached today's limit of 10 tickets. You can raise more after midnight UTC."));
    site();
    await openChat();
    await userEvent.click(await screen.findByRole("button", { name: "Create a ticket" }));
    expect((await screen.findByRole("alert")).textContent).toContain("today's limit of 10 tickets");
    expect(screen.getByRole("textbox", { name: "Your message" })).toBeTruthy();
  });
});

describe("when something goes wrong", () => {
  it.each([
    [409, "Please wait for the answer to your last message.", "Please wait for the answer to your last message."],
    [400, "Please keep your message to 1000 characters or fewer.", "Please keep your message to 1000 characters or fewer."],
    [404, "Not found", "Chat isn't available right now. You can raise a ticket from My tickets instead."],
    [500, "database exploded: confidence reviewer verdict", "Something went wrong on our side. Please try again."],
  ])("shows one friendly line for a %i and gives the typed text back", async (status, detail, shown) => {
    api.chatSend.mockRejectedValue(fail(status, detail));
    site();
    const box = await openChat();
    await userEvent.type(box, "Hello there{enter}");
    expect((await screen.findByRole("alert")).textContent).toBe(shown);
    expect(box.value).toBe("Hello there");
    expect(screen.queryByText("Lumo is typing…")).toBeNull();
  });

  it("never shows an internal word, the AI vendor's name or a confidence anywhere in a full conversation", async () => {
    api.chatSend.mockResolvedValue({ session_id: 9, answered: false, offer_handoff: true, messages: [ASKED, SAFE] });
    site();
    await userEvent.type(await openChat(), "When is the desk open?{enter}");
    await screen.findByText(SAFE.body);
    expect(document.body.textContent).not.toMatch(/claude|anthropic|confidence|reviewer|verdict|outcome/i);
  });
});

describe("the look", () => {
  it("has a mobile layout and the Lumo colours in the style sheet", () => {
    const css = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8");
    expect(css).toMatch(/@media \(max-width: 480px\)[\s\S]*\.chat-panel/);
    expect(css).toMatch(/\.chat-mine \{[^}]*var\(--lime\)/);
    expect(css).toMatch(/\.chat-theirs \{[^}]*var\(--white\)/);
  });

  it("puts Create a ticket on the customer's side (right) and the confirmation on the team's side (left)", () => {
    const css = readFileSync(join(__dirname, "..", "styles.css"), "utf8");
    expect(css).toMatch(/\.chat-offer \{[^}]*justify-content: flex-end/);
    expect(css).toMatch(/\.chat-team-link \{[^}]*align-self: flex-end/);
    expect(css).toMatch(/\.chat-mine \{[^}]*align-self: flex-end/);
    expect(css).toMatch(/\.chat-done \{[^}]*align-self: flex-start/);
  });
});
