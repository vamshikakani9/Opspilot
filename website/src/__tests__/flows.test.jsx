import { readFileSync } from "node:fs";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import App from "../App.jsx";
import { AuthProvider } from "../auth.jsx";
import { PRODUCT } from "../content/product.js";
import { suggest } from "../content.js";
import { composeBody } from "../pages/RaiseTicket.jsx";
import { safeNext } from "../pages/SignIn.jsx";

vi.mock("../api.js", () => ({
  ApiError: class extends Error {},
  api: { me: vi.fn(), login: vi.fn(), logout: vi.fn(), signup: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), createTicket: vi.fn(), confirm: vi.fn(), reopen: vi.fn(), orders: vi.fn(), account: vi.fn(), forgotPassword: vi.fn(), resetPassword: vi.fn() },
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

  it("adds the order number to the ticket text only when given, and never the category", () => {
    expect(composeBody("  I need help  ", "")).toBe("I need help");
    expect(composeBody("I need help", " A-1 ", "Orders & shipping")).toBe("I need help\n\nOrder number: A-1");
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
    expect(screen.queryByLabelText(/Topic/)).toBeNull();
    const order = [...document.querySelectorAll("form label")].map((l) => l.textContent.replace(/\s*\(optional\)/, ""));
    expect(order.slice(0, 3)).toEqual(["Subject", "Category", "Describe what's happening"]);
    await userEvent.type(screen.getByLabelText("Describe what's happening"), "Which languages does live translation support?");
    await userEvent.type(screen.getByLabelText(/Order number/), "L-77");
    await userEvent.selectOptions(screen.getByLabelText(/Category/), "Using Lumo AI");
    await userEvent.click(screen.getByRole("button", { name: "Send ticket" }));
    expect(await screen.findByText("Ticket #41")).toBeTruthy();
    expect(api.createTicket).toHaveBeenCalledWith({ subject: "Languages", body: "Which languages does live translation support?\n\nOrder number: L-77", category: "Using Lumo AI" });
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
    expect(screen.getByText(/Lumo Support team · /)).toBeTruthy();
    expect(screen.queryByText(/Lumo AI support/)).toBeNull();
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
    expect(await screen.findByText(/we're looking at your question/)).toBeTruthy();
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
    expect(screen.getByText(/Lumo Support team · /)).toBeTruthy();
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

describe("the finished look", () => {
  const WAIT = { id: 9, subject: "Charged twice", body: "I was charged twice.", stage: 3, status: "Replied: waiting for you", team: "Billing team", created_at: "2026-01-01T10:00:00Z", updated_at: "2026-01-01T10:06:00Z",
    has_reply: true, attachments: [], can_confirm: true, can_reopen: true, closes_in_seconds: 60, closed_after_seconds: null, notes: [],
    timeline: [{ label: "Received", at: "2026-01-01T10:00:00Z" }, { label: "With our team", at: "2026-01-01T10:00:20Z" }, { label: "Replied", at: "2026-01-01T10:06:00Z" }, { label: "Solved", at: null }],
    replies: [{ text: "Hi, I have refunded the extra payment.\n\nNot quite right? Use the buttons below your reply.", sent_at: "2026-01-01T10:06:00Z", by_ai: false }] };

  it("shows the conversation in time order: your message, our reply, then your note, with the card last", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...WAIT, status: "With our team", stage: 2, can_confirm: false, can_reopen: false, notes: [{ text: "Which languages?", at: "2026-01-01T10:10:00Z" }, { text: "Still charged", at: "2026-01-01T10:20:00Z" }] });
    site("/tickets/9");
    await screen.findByText(/I have refunded/);
    const log = screen.getByRole("log", { name: "Conversation" });
    const order = [...log.querySelectorAll(".bubble")].map((b) => b.className.includes("me") ? "me" : "them");
    expect(order).toEqual(["me", "them", "me", "me"]);
    expect([...log.querySelectorAll(".msg-b")].map((p) => p.textContent).slice(2)).toEqual(["You wrote: Which languages?", "You wrote: Still charged"]);
    expect(within(log).getByText(/Lumo Support team/)).toBeTruthy();
    expect(within(log).queryByText(/Lumo Billing team/)).toBeNull();
  });

  it("shows the small grey AI line under AI-written replies only, and not when the server turns it off", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...WAIT, replies: [{ text: "Hello from the AI.", sent_at: "2026-01-01T10:06:00Z", by_ai: true, ai_note: true },
      { text: "Hello from a person.", sent_at: "2026-01-01T10:07:00Z", by_ai: false, ai_note: false }] });
    site("/tickets/9");
    await screen.findByText(/Hello from the AI/);
    expect(screen.getAllByText("Answered instantly by our AI assistant")).toHaveLength(1);
    expect(screen.getAllByText(/Lumo Support team/).length).toBeGreaterThanOrEqual(2);
  });

  it("shows the polite wait message while a person will reply", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...WAIT, status: "With our team", stage: 2, can_confirm: false, replies: [], pending_message: "Thanks, our team will reply." });
    site("/tickets/9");
    expect(await screen.findByText("Thanks, our team will reply.")).toBeTruthy();
  });

  it("puts the Did this solve your problem card after the thread while waiting", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue(WAIT);
    site("/tickets/9");
    const log = await screen.findByRole("log", { name: "Conversation" });
    const card = screen.getByRole("region", { name: "Did this solve your problem?" });
    expect(log.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(/Not quite right\? Use the buttons below your reply\./)).toBeTruthy();
  });

  it("hides the buttons-below-your-reply line once the ticket is solved or closed", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...WAIT, status: "Solved", stage: 4, can_confirm: false });
    site("/tickets/9");
    await screen.findByText(/I have refunded/);
    expect(screen.queryByText(/Not quite right/)).toBeNull();
  });

  it("names the last timeline step Closed when the ticket closed by itself, and Solved otherwise", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    const done = { ...WAIT, stage: 4, can_confirm: false, timeline: WAIT.timeline.map((s) => ({ ...s, at: "2026-01-01T10:09:00Z" })) };
    api.ticket.mockResolvedValue({ ...done, status: "Closed", closed_after_seconds: 180 });
    site("/tickets/9");
    const steps = await screen.findByRole("list", { name: "Progress" });
    expect(within(steps).getByText("Closed")).toBeTruthy();
    expect(within(steps).queryByText("Solved")).toBeNull();
  });

  it("keeps Solved on the timeline when the customer confirmed", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.ticket.mockResolvedValue({ ...WAIT, status: "Solved", stage: 4, can_confirm: false, timeline: WAIT.timeline.map((s) => ({ ...s, at: "2026-01-01T10:09:00Z" })) });
    site("/tickets/9");
    expect(within(await screen.findByRole("list", { name: "Progress" })).getByText("Solved")).toBeTruthy();
  });

  it("offers up to 3 matching guides after 3 characters of the subject and still sends the ticket as before", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.createTicket.mockResolvedValue({ id: 5, subject: "Battery drains fast" });
    site("/tickets/new");
    const subject = await screen.findByLabelText("Subject");
    await userEvent.type(subject, "ba");
    await new Promise((r) => setTimeout(r, 400));
    expect(screen.queryByRole("complementary", { name: "Suggested guides" })).toBeNull();
    await userEvent.type(subject, "ttery drains fast");
    const box = await screen.findByRole("complementary", { name: "Suggested guides" });
    expect(within(box).getByText("These guides might help")).toBeTruthy();
    expect(within(box).getAllByRole("link").length).toBeLessThanOrEqual(3);
    expect(within(box).getByRole("link", { name: "Charging and battery" }).getAttribute("href")).toBe("/help/charging-and-battery");
    expect(within(box).getByText("Didn't find it? Carry on and send your ticket.")).toBeTruthy();
    await userEvent.type(screen.getByLabelText(/Describe what/), "The battery runs out in two hours.");
    await userEvent.click(screen.getByRole("button", { name: "Send ticket" }));
    await waitFor(() => expect(api.createTicket).toHaveBeenCalled());
  });

  it("suggests nothing for a subject with no matching words", async () => {
    expect(suggest("zzqx")).toEqual([]);
    expect(suggest("ab")).toEqual([]);
    expect(suggest("battery charging case", 3).length).toBeLessThanOrEqual(3);
  });

  it("shows no placeholder such as [PRICE] anywhere on the home page, in either billing period, or in a help article", async () => {
    const { unmount } = site("/");
    await userEvent.click(screen.getByRole("button", { name: "Yearly" }));
    expect(document.body.textContent).toContain(PRODUCT.glassesPrice);
    expect(document.body.textContent).toContain(`${PRODUCT.proYearly}/year`);
    expect(document.body.textContent).not.toMatch(/\[[A-Z][A-Z ]+\]/);
    await userEvent.click(screen.getByRole("button", { name: "Monthly" }));
    expect(document.body.textContent).toContain(`${PRODUCT.proMonthly}/month`);
    expect(document.body.textContent).toContain(`${PRODUCT.batteryHours} h`);
    unmount();
    site("/help/charging-and-battery");
    await screen.findByRole("heading", { name: "Charging and battery" });
    expect(document.body.textContent).not.toMatch(/\[[A-Z][A-Z ]+\]/);
    expect(document.body.textContent).toContain(`Updated ${PRODUCT.updated}`);
  });

  it("has no picture placeholder boxes left, and the drawn visuals are hidden from screen readers", () => {
    site("/");
    expect(document.querySelector("[data-picture-slot]")).toBeNull();
    for (const svg of document.querySelectorAll("svg.art-glasses, svg.art-landmark, svg.art-battery")) expect(svg.getAttribute("aria-hidden")).toBe("true");
    expect(document.querySelectorAll("svg.art-glasses, svg.art-landmark, svg.art-battery")).toHaveLength(3);
  });

  it("reveals the translation caption word by word unless the visitor asked for reduced motion", async () => {
    const real = window.matchMedia;
    window.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
    try {
      site("/");
      expect(screen.queryByText('"Where can I buy train tickets?"')).toBeNull();
      expect(await screen.findByText('"Where can I buy train tickets?"', {}, { timeout: 3000 })).toBeTruthy();
    } finally {
      window.matchMedia = real;
    }
  });
});

describe("the battery tile", () => {
  it("styles the number as the big figure and the h as the small unit, even inside the tile's paragraph rule", () => {
    const css = readFileSync("src/styles.css", "utf8");
    expect(css).toMatch(/\.b-battery \.big-num \{[^}]*font-size: 64px/);
    expect(css).toMatch(/\.b-battery \.big-num span \{[^}]*font-size: 24px/);
    site("/");
    const num = document.querySelector(".b-battery .big-num");
    expect(num.firstChild.textContent).toBe(String(PRODUCT.batteryHours));
    expect(num.querySelector("span").textContent.trim()).toBe("h");
  });
});

describe("track order and account pages", () => {
  const ORDER = { order_number: "LUMO-20791", items: "Lumo Glasses (clear lenses)", status: "shipped", carrier: "DHL", tracking_number: "DHL4471920038",
    shipped_at: "2027-01-01T10:00:00Z", estimated_delivery: "2027-01-05", delivered_at: null, created_at: "2026-12-30T10:00:00Z" };

  it("shows each order with its status, carrier, tracking number and expected date", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.orders.mockResolvedValue([ORDER, { ...ORDER, order_number: "LUMO-20792", status: "delayed", tracking_number: "1Z88" }]);
    site("/orders");
    expect(await screen.findByText("LUMO-20791")).toBeTruthy();
    expect(screen.getByText("Shipped", { selector: ".t-status" })).toBeTruthy();
    expect(screen.getByText("DHL4471920038")).toBeTruthy();
    expect(screen.getByText("Delayed", { selector: ".t-status" })).toBeTruthy();
    expect(screen.getByText(/taking longer than planned/)).toBeTruthy();
    expect(screen.getAllByRole("list", { name: /Progress for/ })).toHaveLength(2);
    expect(document.body.textContent).not.toMatch(/shipping_address|Hidden Road/);
  });

  it("says so when there are no orders and sends a signed-out visitor to sign in", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.orders.mockResolvedValue([]);
    const { unmount } = site("/orders");
    expect(await screen.findByText("You haven't placed an order yet.")).toBeTruthy();
    unmount();
    api.me.mockRejectedValue(new Error("401"));
    site("/orders");
    expect(await screen.findByRole("heading", { name: /sign in/i })).toBeTruthy();
  });

  it("shows the plan and the invoices on the account page, with no action buttons yet", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.account.mockResolvedValue({ plan: { plan: "ai_pro_monthly", plan_label: "Lumo AI Pro, monthly", status: "active", renews_at: "2027-02-01", paused_until: null },
      invoices: [{ invoice_number: "INV-30100", order_number: null, description: "Lumo AI Pro, monthly", amount: 9, issued_at: "2027-01-01T00:00:00Z" }] });
    site("/account");
    expect(await screen.findByText("Lumo AI Pro, monthly", { selector: "strong" })).toBeTruthy();
    expect(screen.getByText(/Renews on/)).toBeTruthy();
    expect(screen.getByText("INV-30100")).toBeTruthy();
    expect(screen.getByText("$9.00")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /pause|cancel|email me/i })).toBeNull();
  });

  it("shows a friendly line when there is no plan", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.account.mockResolvedValue({ plan: null, invoices: [] });
    site("/account");
    expect(await screen.findByText(/You don't have Lumo AI Pro/)).toBeTruthy();
    expect(screen.getByText("No invoices yet.")).toBeTruthy();
  });

  it("links Track order in the menu to the real page and shows Account only when signed in", async () => {
    api.me.mockResolvedValue(CUSTOMER);
    api.tickets.mockResolvedValue([]);
    site("/help");
    expect(await screen.findByRole("link", { name: "Account" })).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Track order" })[0].getAttribute("href")).toBe("/orders");
  });
});

describe("forgot and reset password", () => {
  it("links to Forgot password from the sign-in page", async () => {
    site("/signin");
    await userEvent.click(await screen.findByRole("link", { name: "Forgot password?" }));
    expect(await screen.findByRole("heading", { name: /forgot your/i })).toBeTruthy();
  });

  it("shows the same sentence the API returns and no account details", async () => {
    api.forgotPassword.mockResolvedValue({ message: "If that account exists, we have sent a link." });
    site("/forgot-password");
    await userEvent.type(screen.getByLabelText("Username or email"), "  pat@example.com ");
    await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    expect((await screen.findByRole("status")).textContent).toContain("If that account exists");
    expect(api.forgotPassword).toHaveBeenCalledWith("pat@example.com");
    expect(screen.queryByText(/open the reset link/)).toBeNull();
  });

  it("offers the demo link only when the API sends one", async () => {
    api.forgotPassword.mockResolvedValue({ message: "Sent.", demo_link: "/reset-password?token=abc" });
    site("/forgot-password");
    await userEvent.type(screen.getByLabelText("Username or email"), "pat");
    await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    const link = await screen.findByRole("link", { name: "open the reset link" });
    expect(link.getAttribute("href")).toBe("/reset-password?token=abc");
  });

  it("shows an error from the server on the forgot form", async () => {
    api.forgotPassword.mockRejectedValue(new Error("Too many requests. Please try again in a few minutes."));
    site("/forgot-password");
    await userEvent.type(screen.getByLabelText("Username or email"), "pat");
    await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Too many requests");
  });

  it("changes the password with the token from the link and sends the customer to sign in", async () => {
    api.resetPassword.mockResolvedValue({ ok: true });
    site("/reset-password?token=tok123");
    await userEvent.type(screen.getByLabelText("New password"), "brand-new-1");
    await userEvent.type(screen.getByLabelText("Type it again"), "brand-new-1");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect((await screen.findByRole("status")).textContent).toContain("Your password has been changed");
    expect(api.resetPassword).toHaveBeenCalledWith("tok123", "brand-new-1");
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe("/signin");
  });

  it("checks length and matching before sending anything", async () => {
    site("/reset-password?token=tok123");
    await userEvent.type(screen.getByLabelText("New password"), "short");
    await userEvent.type(screen.getByLabelText("Type it again"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect((await screen.findByRole("alert")).textContent).toContain("at least 8");
    await userEvent.clear(screen.getByLabelText("New password"));
    await userEvent.type(screen.getByLabelText("New password"), "longenough1");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect((await screen.findByRole("alert")).textContent).toContain("not the same");
    expect(api.resetPassword).not.toHaveBeenCalled();
  });

  it("explains an expired link and offers a new one", async () => {
    api.resetPassword.mockRejectedValue(new Error("This reset link is not valid or has expired. Ask for a new one."));
    site("/reset-password?token=old");
    await userEvent.type(screen.getByLabelText("New password"), "longenough1");
    await userEvent.type(screen.getByLabelText("Type it again"), "longenough1");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect((await screen.findByRole("alert")).textContent).toContain("not valid or has expired");
    expect(screen.getByRole("link", { name: "Ask for a new link" }).getAttribute("href")).toBe("/forgot-password");
  });

  it("shows a missing-code message when the link has no token", () => {
    site("/reset-password");
    expect(screen.getByText(/missing its code/)).toBeTruthy();
    expect(screen.queryByLabelText("New password")).toBeNull();
  });
});
