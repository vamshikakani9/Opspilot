import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";
import { composeBody } from "../pages/RaiseTicket.jsx";
import { safeNext } from "../pages/SignIn.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), login: vi.fn(), logout: vi.fn(), signup: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), createTicket: vi.fn(), confirm: vi.fn(), reopen: vi.fn() },
}));

const CUSTOMER = { id: 5, username: "pat", display_name: "Pat", role: "customer" };

/** Renders the whole site at a path with the real auth provider and the mocked API. */
function site(path) {
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
}

beforeEach(() => {
  vi.resetAllMocks();
  api.me.mockRejectedValue(new Error("401"));
  api.logout.mockResolvedValue({});
});

describe("helpers", () => {
  it("only follows a next address that is a path on this site", () => {
    expect(safeNext("/tickets/new")).toBe("/tickets/new");
    expect(safeNext("https://evil.example")).toBe("/tickets");
    expect(safeNext("//evil.example")).toBe("/tickets");
    expect(safeNext(null)).toBe("/tickets");
  });

  it("adds the order number and topic to the ticket text only when given", () => {
    expect(composeBody("  I need help  ", "", "")).toBe("I need help");
    expect(composeBody("I need help", " A-1 ", "Orders & shipping")).toBe("I need help\n\nOrder number: A-1\nTopic: Orders & shipping");
  });
});

describe("raising a ticket", () => {
  it("sends a signed-out visitor to sign in and returns them to the ticket form afterwards", async () => {
    api.login.mockResolvedValue(CUSTOMER);
    site("/tickets/new");
    await screen.findByRole("heading", { name: /sign in/i });
    await userEvent.type(screen.getByLabelText("Username"), "pat");
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: /raise a ticket/i })).toBeTruthy();
    expect(api.login).toHaveBeenCalledWith("pat", "secret-pass");
  });

  it("returns a new account to the ticket form too", async () => {
    api.signup.mockResolvedValue(CUSTOMER);
    site("/signup?next=%2Ftickets%2Fnew");
    await userEvent.type(screen.getByLabelText("Your name"), "Pat Doe");
    await userEvent.type(screen.getByLabelText("Email"), "pat@example.com");
    await userEvent.type(screen.getByLabelText("Username"), "pat");
    await userEvent.type(screen.getByLabelText("Password"), "longenough1");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("heading", { name: /raise a ticket/i })).toBeTruthy();
    expect(api.signup).toHaveBeenCalledWith({ name: "Pat Doe", email: "pat@example.com", username: "pat", password: "longenough1" });
  });

  it("shows the API's message when sign-up is refused", async () => {
    api.signup.mockRejectedValue(new Error("We couldn't create that account."));
    site("/signup");
    for (const [l, v] of [["Your name", "Pat"], ["Email", "p@e.co"], ["Username", "pat"], ["Password", "longenough1"]]) await userEvent.type(screen.getByLabelText(l), v);
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect((await screen.findByRole("alert")).textContent).toContain("couldn't create");
  });

  it("posts subject and description with the optional fields, then confirms the ticket number and links to My tickets", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.createTicket.mockResolvedValue({ id: 41, subject: "Languages" });
    site("/tickets/new");
    await userEvent.type(await screen.findByLabelText("Subject"), "Languages");
    await userEvent.type(screen.getByLabelText("Describe what's happening"), "Which languages does live translation support?");
    await userEvent.type(screen.getByLabelText(/Order number/), "L-77");
    await userEvent.selectOptions(screen.getByLabelText(/Topic/), "Using Lumo AI");
    await userEvent.click(screen.getByRole("button", { name: "Send ticket" }));
    expect(await screen.findByText("Ticket #41")).toBeTruthy();
    expect(api.createTicket).toHaveBeenCalledWith({ subject: "Languages", body: "Which languages does live translation support?\n\nOrder number: L-77\nTopic: Using Lumo AI" });
    expect(screen.getByRole("link", { name: "Go to My tickets" }).getAttribute("href")).toBe("/tickets");
  });

  it("refuses a too-short description before calling the API", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    site("/tickets/new");
    await userEvent.type(await screen.findByLabelText("Subject"), "Hi");
    await userEvent.type(screen.getByLabelText("Describe what's happening"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Send ticket" }));
    expect((await screen.findByRole("alert")).textContent).toContain("at least 10");
    expect(api.createTicket).not.toHaveBeenCalled();
  });

  it("treats a signed-in team member as signed out on the website", async () => {
    api.me.mockResolvedValue({ id: 1, username: "sara.lead", display_name: "Sara", role: "ops_lead" });
    site("/tickets");
    expect(await screen.findByRole("heading", { name: /sign in/i })).toBeTruthy();
  });
});

describe("my tickets", () => {
  const base = { id: 9, subject: "Languages", body: "Which languages?", stage: 4, status: "Solved", team: "Support team", created_at: "2026-01-01T10:00:00Z", updated_at: "2026-01-01T10:06:00Z", has_reply: true, attachments: [],
    timeline: [{ label: "Received", at: "2026-01-01T10:00:00Z" }, { label: "With our team", at: "2026-01-01T10:00:20Z" }, { label: "Replied", at: "2026-01-01T10:06:00Z" }, { label: "Solved", at: "2026-01-01T10:06:00Z" }] };

  it("lists the customer's tickets", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.tickets.mockResolvedValue([base]);
    site("/tickets");
    expect(await screen.findByText("Languages")).toBeTruthy();
    expect(screen.getByText("Solved")).toBeTruthy();
  });

  const WAIT = { ...base, stage: 3, status: "Replied: waiting for you", can_confirm: true, can_reopen: true, closes_in_seconds: 90, closed_after_seconds: null,
    replies: [{ text: "Live translation supports English, Spanish, Japanese, French and Hindi.", sent_at: "2026-01-01T10:06:00Z", by_ai: true }] };

  it("shows a reply with the Did this solve your problem card and a live countdown, and Yes, solved confirms", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue(WAIT);
    api.confirm.mockResolvedValue({ ...base, can_confirm: false, can_reopen: true, replies: WAIT.replies });
    site("/tickets/9");
    expect(await screen.findByText(/Live translation supports English/)).toBeTruthy();
    expect(screen.getByText(/Answered by Lumo AI support/)).toBeTruthy();
    expect(screen.getByText(/closes automatically in 1:\d\d/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Still need help?" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Yes, solved" }));
    await waitFor(() => expect(api.confirm).toHaveBeenCalledWith("9"));
    expect(await screen.findByText(/we've marked this as solved/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Yes, solved" })).toBeNull();
  });

  it("No, I still need help asks for an optional note (500 characters) and sends it with the reopen", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue(WAIT);
    api.reopen.mockResolvedValue({ ...base, stage: 2, status: "With our team", can_confirm: false, can_reopen: false, replies: WAIT.replies });
    site("/tickets/9");
    await userEvent.click(await screen.findByRole("button", { name: "No, I still need help" }));
    const box = screen.getByLabelText(/What's still not working/);
    expect(box.getAttribute("maxlength")).toBe("500");
    await userEvent.type(box, "Still charged");
    await userEvent.click(screen.getByRole("button", { name: "Send to our team" }));
    await waitFor(() => expect(api.reopen).toHaveBeenCalledWith("9", "Still charged"));
    expect(await screen.findByText(/person on our team will take it from here/)).toBeTruthy();
  });

  it("shows how long a closed ticket waited and lets the customer reopen it while allowed", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...base, status: "Closed", can_confirm: false, can_reopen: true, closed_after_seconds: 3 * 86400, closes_in_seconds: null, replies: WAIT.replies });
    site("/tickets/9");
    expect(await screen.findByText(/Closed after 3 days with no reply/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reopen this ticket" })).toBeTruthy();
  });

  it("lists a ticket with a reply waiting first, with the lime status, and puts a dot on My tickets", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.tickets.mockResolvedValue([{ ...base, id: 1, subject: "Older solved" }, { ...WAIT, id: 2, subject: "Waiting one" }]);
    site("/tickets");
    await screen.findByText("Waiting one");
    const links = screen.getAllByRole("link").filter((a) => a.className.includes("t-card"));
    expect(links[0].textContent).toContain("Waiting one");
    expect(screen.getAllByText("Replied: waiting for you").length).toBeGreaterThan(0);
    expect(screen.getByRole("img", { name: "a reply is waiting for you" })).toBeTruthy();
  });

  it("shows no dot when nothing is waiting", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.tickets.mockResolvedValue([base]);
    site("/tickets");
    await screen.findByText("Languages");
    expect(screen.queryByRole("img", { name: "a reply is waiting for you" })).toBeNull();
  });

  it("shows no Still need help button on a reply a person wrote", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...base, replies: [{ text: "Hello from a person", sent_at: "2026-01-01T10:06:00Z", by_ai: false }], can_reopen: false });
    site("/tickets/9");
    expect(await screen.findByText("Hello from a person")).toBeTruthy();
    expect(screen.getByText(/Reply from the Lumo support team/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Still need help?" })).toBeNull();
  });
});

describe("the home page", () => {
  it("answers a typed question from the help articles and offers to raise a ticket", async () => {
    site("/");
    await userEvent.type(screen.getByLabelText("What do you need help with?"), "Which languages does live translation support?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText("Supported languages for live translation")).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Raise a ticket" }).length).toBeGreaterThan(0);
  });

  it("changes the translation card when a language is chosen", async () => {
    site("/");
    await userEvent.click(screen.getByRole("button", { name: "Japanese" }));
    expect(screen.getByText('"The museum opens at ten."')).toBeTruthy();
  });
});
