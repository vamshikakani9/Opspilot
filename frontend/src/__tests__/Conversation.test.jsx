import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Tickets from "../pages/Tickets.jsx";

vi.mock("../api.js", () => ({
  api: { health: vi.fn(), backlogStatus: vi.fn(), tickets: vi.fn(), ticket: vi.fn(), steps: vi.fn(), customers: vi.fn(), team: vi.fn(), approve: vi.fn(), reject: vi.fn(), regenerate: vi.fn() },
}));

const ANITA = { id: 1, username: "anita.ops", display_name: "Anita Rao", role: "ops_specialist" };
const base = { customer_email: "c@x.com", created_at: "2026-01-01T00:00:00", priority: "low", sentiment: "neutral", body: "My glasses do not connect", category: "technical", summary: "s",
  assigned_to: 1, assignee_name: "Anita Rao", assignment_source: "claude", can_decide: true, can_reassign: false, attachments: [], security_flags: [],
  auto_reply_state: null, auto_close_seconds_left: null, reopen_note: null, reopened_at: null, auto_draft_state: null, auto_draft_reply_id: null, replies: [] };
const T = (over) => ({ ...base, id: 9, subject: "Ticket 9", status: "triaged", ...over });
const step = (id, action, at, extra = {}) => ({ id, actor: "x", action, detail: "", outcome: "", created_at: at, ...extra });

beforeEach(() => {
  vi.clearAllMocks();
  api.tickets.mockResolvedValue([]);
  api.team.mockResolvedValue([]);
  api.customers.mockResolvedValue([]);
  api.health.mockResolvedValue({ auto_triage: true });
  api.backlogStatus.mockResolvedValue({ running: false, total: 0, processed: 0, done: 0, failed: 0, skipped: 0, stopped_reason: null, errors: [] });
  api.steps.mockResolvedValue([]);
});

const open = async (t) => {
  api.ticket.mockResolvedValue(t);
  render(<Tickets user={ANITA} openId={t.id} />);
  return within(await screen.findByRole("region", { name: "Conversation" }));
};

describe("the Conversation section", () => {
  it("shows the customer's messages, every sent reply and what the customer did, in time order, with the draft last", async () => {
    api.steps.mockResolvedValue([
      step(1, "ticket_confirmed", "2026-01-01T00:20:00"),
      step(2, "ticket_reopened", "2026-01-01T00:30:00"),
      step(3, "plan_action_confirmed", "2026-01-01T00:12:00", { detail: "action=1 choice=pause subscription=2" }),
      step(4, "ticket_auto_closed", "2026-01-01T00:50:00"),
    ]);
    const c = await open(T({
      reopen_note: "Still not connecting after the reset", reopened_at: "2026-01-01T00:30:00",
      replies: [
        { id: 3, status: "pending", source: null, draft: "Please try holding the button for 10 seconds.", reviewer: null, decided_at: null },
        { id: 2, status: "sent", source: "ai_edited", draft: "I have reset your pairing.", reviewer: "anita.ops", reviewer_name: "Anita Rao", decided_at: "2026-01-01T00:40:00" },
        { id: 1, status: "sent", source: "ai", draft: "Try restarting the glasses.", reviewer: "auto_reply", reviewer_name: null, decided_at: "2026-01-01T00:05:00" },
        { id: 0, status: "rejected", source: null, draft: "A rejected draft", reviewer: "anita.ops", decided_at: "2026-01-01T00:01:00" }],
    }));
    const order = [...document.querySelectorAll(".convo > li")].map((li) => li.textContent);
    const find = (re) => order.findIndex((x) => re.test(x));
    const seq = [/My glasses do not connect/, /AI auto-reply.*Try restarting/, /Customer paused their plan/, /Customer confirmed it is solved/, /Customer asked for more help/,
      /Customer note.*Still not connecting/, /Anita Rao · approved and sent.*reset your pairing/, /Closed automatically/].map(find);
    expect(seq.every((i) => i >= 0)).toBe(true);
    expect([...seq].sort((a, b) => a - b)).toEqual(seq);
    expect(c.queryByText(/A rejected draft/)).toBeNull();
    const draft = c.getByText("Draft, not sent");
    expect(draft.compareDocumentPosition(c.getByText(/reset your pairing/)) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
    expect(c.getByLabelText("Draft reply").value).toBe("Please try holding the button for 10 seconds.");
    for (const name of [/Approve/, /Reject/, /Regenerate/]) expect(c.getByRole("button", { name })).toBeTruthy();
  });

  it("is read-only apart from Edit ticket and the draft's own buttons, and has no draft box when nothing is pending", async () => {
    const c = await open(T({ replies: [{ id: 1, status: "sent", source: "ai", draft: "Hello", reviewer: "auto_reply", decided_at: "2026-01-01T00:05:00" }] }));
    expect(c.getAllByRole("button").map((b) => b.textContent)).toEqual(["Edit ticket"]);
    expect(c.queryByText("Draft, not sent")).toBeNull();
    fireEvent.click(c.getByRole("button", { name: "Edit ticket" }));
    expect(await screen.findByText(/Save/)).toBeTruthy();
  });

  it("says there is no draft yet on a ticket with no reply", async () => {
    const c = await open(T());
    expect(c.getByText(/No drafts yet/)).toBeTruthy();
    expect(c.getByText("My glasses do not connect")).toBeTruthy();
  });
});

describe("the reopen outcomes", () => {
  const PENDING = { id: 5, status: "pending", source: null, draft: "Thanks for the details; here is what to try next.", reviewer: null, decided_at: null };

  it("labels the draft with the reason a person takes over, and names the steps in words", async () => {
    api.steps.mockResolvedValue([
      step(1, "reopen_reanalysed", "2026-01-01T00:30:30", { outcome: "Nothing changed; category unchanged, assignee kept" }),
      step(2, "auto_draft_after_reopen", "2026-01-01T00:31:00", { outcome: "Draft prepared for the customer's note. Second request for help: a person takes over" })]);
    const c = await open(T({ reopened_at: "2026-01-01T00:30:00", reopen_note: "Still broken", auto_draft_state: "drafted", auto_draft_reply_id: 5,
      auto_draft_reason: "Second request for help: a person takes over", replies: [PENDING] }));
    expect(c.getByText("Draft, not sent")).toBeTruthy();
    expect(c.getByText("Draft prepared for the customer's note, waiting for your approval")).toBeTruthy();
    expect(c.getByText("Second request for help: a person takes over")).toBeTruthy();
    expect((await screen.findAllByText("Draft prepared for the customer's note")).length).toBeGreaterThan(0);
    expect((await screen.findAllByText("Re-analysed after the customer asked for more help")).length).toBeGreaterThan(0);
  });

  it("shows the one AI follow-up as 'AI auto-reply (follow-up)' and its step as 'AI follow-up sent'", async () => {
    api.steps.mockResolvedValue([step(1, "auto_reply_followup_sent", "2026-01-01T00:36:00", { outcome: "Follow-up sent by the AI after the hold" })]);
    const c = await open(T({ reopened_at: "2026-01-01T00:30:00", reopen_note: "Does it work on Android?",
      replies: [{ id: 2, status: "sent", source: "ai", draft: "Yes, it works on Android.", reviewer: "auto_reply", decided_at: "2026-01-01T00:36:00" },
        { id: 1, status: "sent", source: "ai", draft: "Try restarting.", reviewer: "auto_reply", decided_at: "2026-01-01T00:05:00" }] }));
    expect(c.getByText("AI auto-reply (follow-up)")).toBeTruthy();
    expect(c.getAllByText("AI auto-reply")).toHaveLength(1);
    expect((await screen.findAllByText("AI follow-up sent")).length).toBeGreaterThan(0);
  });

  it("shows the current state instead of the stale automatic-reply line", async () => {
    await open(T({ reopened_at: "2026-01-01T00:30:00", auto_draft_state: "drafting" }));
    expect(screen.getByText("Preparing a draft for the customer's note…")).toBeTruthy();
    expect(screen.queryByText(/an AI reply is being sent automatically/)).toBeNull();
  });
});

describe("every note and the plain step names", () => {
  it("shows every customer note in time order between the replies", async () => {
    const c = await open(T({ reopened_at: "2026-01-01T00:50:00", notes: [{ text: "First note", at: "2026-01-01T00:20:00" }, { text: "Second note", at: "2026-01-01T00:50:00" }],
      replies: [{ id: 1, status: "sent", source: "ai_edited", draft: "Reply one", reviewer: "a", reviewer_name: "Anita Rao", decided_at: "2026-01-01T00:30:00" }] }));
    const order = [...document.querySelectorAll(".convo > li")].map((li) => li.textContent);
    const at = (re) => order.findIndex((x) => re.test(x));
    expect([at(/First note/), at(/Reply one/), at(/Second note/)].every((i) => i >= 0)).toBe(true);
    expect(at(/First note/)).toBeLessThan(at(/Reply one/));
    expect(at(/Reply one/)).toBeLessThan(at(/Second note/));
    expect(c.getAllByText("Customer note")).toHaveLength(2);
  });

  it("names the agent's tool steps in plain words", async () => {
    api.steps.mockResolvedValue([step(1, "tool:search_docs", "2026-01-01T00:01:00", { detail: "{}" }), step(2, "tool:get_customer_history", "2026-01-01T00:02:00", { detail: "{}" }),
      step(3, "tool:draft_reply", "2026-01-01T00:03:00", { detail: "{}" })]);
    await open(T());
    for (const name of ["Help articles searched", "Customer history checked", "Draft written"]) expect((await screen.findAllByText(name)).length).toBeGreaterThan(0);
    expect(screen.queryByText("search_docs")).toBeNull();
  });
});

describe("the Live chat panel", () => {
  const chat = {
    session_id: 4, handed_off_at: "2026-01-01T00:10:00",
    messages: [
      { id: 1, role: "customer", body: "Where is my order?", created_at: "2026-01-01T00:01:00", outcome: null },
      { id: 2, role: "ai", body: "It ships on Monday.", created_at: "2026-01-01T00:01:10", outcome: "answered: confidence 0.95; 2 sources; reviewer approved – matches the document" },
      { id: 3, role: "customer", body: "Refund my money", created_at: "2026-01-01T00:02:00", outcome: null },
      { id: 4, role: "system", body: "Our team can sort this out for you. Tap Create a ticket and we'll take it from here.", created_at: "2026-01-01T00:02:05", outcome: "handoff: own-money question" },
    ],
  };

  it("shows the header line, the transcript in order and a plain-words outcome under each AI turn", async () => {
    const convo = await open(T({ live_chat: chat }));
    const panel = convo.getByRole("region", { name: "Live chat" });
    expect(panel.textContent).toContain("Came from live chat · handed to our team at");
    const texts = within(panel).getAllByRole("listitem").map((li) => li.querySelector(".body").textContent);
    expect(texts).toEqual(["Where is my order?", "It ships on Monday.", "Refund my money", "Our team can sort this out for you. Tap Create a ticket and we'll take it from here."]);
    expect(within(panel).getByText("Answered by the AI after the AI reviewer approved it")).toBeTruthy();
    expect(within(panel).getByText("Not answered by the AI: own-money question. The customer was offered a person")).toBeTruthy();
    expect(panel.textContent).not.toMatch(/claude|confidence|handoff:|answered:/i);
  });

  it("says a reviewer hold in words", async () => {
    const held = { ...chat, messages: [{ id: 9, role: "system", body: "x", created_at: "2026-01-01T00:02:05", outcome: "handoff: held by the reviewer: The reply states hours that are not in the document" }] };
    const convo = await open(T({ live_chat: held }));
    expect(convo.getByText(/Not sent: held by the AI reviewer \(The reply states hours/)).toBeTruthy();
  });

  it("shows no panel on a ticket that did not come from a chat", async () => {
    const convo = await open(T({ live_chat: null }));
    expect(convo.queryByRole("region", { name: "Live chat" })).toBeNull();
    expect(convo.queryByText(/Came from live chat/)).toBeNull();
  });

  it("shows the plain-words agent steps for a chat hand-over and an attached held reply", async () => {
    api.steps.mockResolvedValue([step(1, "live_chat_handed_off", "2026-01-01T00:10:00"), step(2, "live_chat_draft_attached", "2026-01-01T00:10:05")]);
    await open(T({ live_chat: chat }));
    expect(await screen.findByText("Came from live chat: a person answers")).toBeTruthy();
    expect(screen.getByText("Held chat reply attached as the draft")).toBeTruthy();
  });
});
