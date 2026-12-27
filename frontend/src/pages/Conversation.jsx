import { ago, fmt } from "../hooks.js";

const ACTION_LINES = {
  ticket_confirmed: "Customer confirmed it is solved",
  ticket_solved_by_action: "Solved: the customer confirmed the change",
  ticket_reopened: "Customer asked for more help",
  ticket_auto_closed: "Closed automatically: the customer did not reply",
  address_action_confirmed: "Customer changed the delivery address",
  address_action_declined: "Customer declined the address change",
  address_action_undone: "Customer undid the address change",
  invoice_resent: "Customer asked for an invoice copy, sent to their account email",
  invoice_action_declined: "Customer declined the invoice copy",
  plan_action_declined: "Customer declined the plan change",
  plan_action_undone: "Customer undid the plan change",
};

/** Turns an audit step into the small grey event line for the conversation, or null when it is not a customer-visible event. */
function eventLine(s) {
  if (s.action === "plan_action_confirmed") {
    const choice = /choice=(\w+)/.exec(s.detail || "");
    return choice && choice[1] === "pause" ? "Customer paused their plan" : choice && choice[1] === "cancel" ? "Customer chose to cancel their plan at the end of the period" : "Customer confirmed a plan change";
  }
  return ACTION_LINES[s.action] || null;
}

/** Says in plain words what the AI did with one chat turn, from the team-only outcome text; "" when there is none. */
export function chatOutcome(raw) {
  if (!raw) return "";
  if (raw.startsWith("answered")) return `Answered by the AI${/reviewer approved/.test(raw) ? " after the AI reviewer approved it" : ""}`;
  if (raw.startsWith("account_pointer")) return "Pointed the customer to their Account page";
  const held = /^handoff: held by the reviewer: (.*)$/.exec(raw);
  if (held) return `Not sent: held by the AI reviewer (${held[1]}). The customer was offered a person`;
  if (raw.startsWith("handoff: ")) return `Not answered by the AI: ${raw.slice(9)}. The customer was offered a person`;
  return raw;
}

/** The "Live chat" panel on a ticket that came from a chat: a header line and the transcript with a small grey outcome line under each AI turn. */
function LiveChat({ chat }) {
  return (
    <section className="live-chat-panel" aria-label="Live chat">
      <h4>Live chat</h4>
      <p className="meta">Came from live chat · handed to our team at <span title={fmt(chat.handed_off_at)}>{fmt(chat.handed_off_at)}</span></p>
      <ol className="convo">
        {chat.messages.map((m) => (
          <li key={m.id} className={`convo-msg ${m.role === "customer" ? "from-customer" : "from-ai"}`}>
            <div className="meta"><strong>{m.role === "customer" ? "Customer" : m.role === "ai" ? "AI" : "Automatic message"}</strong> · <span title={fmt(m.created_at)}>{ago(m.created_at)}</span></div>
            <p className="body">{m.body}</p>
            {m.role !== "customer" && m.outcome && <p className="meta chat-outcome">{chatOutcome(m.outcome)}</p>}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Reads an API timestamp (UTC without a Z) as milliseconds; items without one sort last. */
function ms(iso) {
  return iso ? new Date(iso + (iso.endsWith("Z") ? "" : "Z")).getTime() : Infinity;
}

/** Who sent a reply, in words: the AI auto-reply, or the person who approved it. */
function sender(r, t) {
  const followup = r.source === "ai" && t.reopened_at && ms(r.decided_at) >= ms(t.reopened_at);
  return r.source === "ai" ? (followup ? "AI auto-reply (follow-up)" : "AI auto-reply") : `${r.reviewer_name || r.reviewer || "A team member"} · approved and sent`;
}

/** Builds the time-ordered conversation items from the ticket, its steps and every note the customer wrote. */
export function conversationItems(t, steps) {
  const items = [{ kind: "customer", who: t.customer_email, text: t.body, at: t.created_at, key: "first" }];
  for (const r of t.replies || []) {
    if (r.status === "sent") items.push({ kind: "reply", who: sender(r, t), ai: r.source === "ai", text: r.draft, at: r.decided_at, key: `r${r.id}` });
  }
  for (const s of steps || []) {
    const text = eventLine(s);
    if (text) items.push({ kind: "event", text, at: s.created_at, key: `s${s.id}` });
  }
  // Every note the customer wrote is stored in order; a ticket from before that has only the latest one on the ticket itself.
  const notes = (t.notes || []).length ? t.notes : (t.reopen_note ? [{ text: t.reopen_note, at: t.reopened_at }] : []);
  notes.forEach((n, i) => items.push({ kind: "customer", who: "Customer note", text: n.text, at: n.at, key: `note${i}`, after: true }));
  return items.map((it, i) => ({ ...it, i })).sort((a, b) => ms(a.at) - ms(b.at) || (a.after ? 1 : 0) - (b.after ? 1 : 0) || a.i - b.i);
}

/** The "Conversation" section at the top of an ops ticket page: the customer's messages, every sent reply and what the customer did, in time order.
 *  Read-only; `children` (the pending draft with its buttons) sit at the bottom, and `onEdit` opens the ticket editor. */
export default function Conversation({ t, steps, onEdit, children }) {
  return (
    <section className="card conversation" aria-label="Conversation">
      <div className="draft-head">
        <h3>Conversation</h3>
        <button className="link" onClick={onEdit}>Edit ticket</button>
      </div>
      <ol className="convo">
        {conversationItems(t, steps).map((it) => it.kind === "event" ? (
          <li key={it.key} className="convo-event meta" title={fmt(it.at)}>{it.text} · {ago(it.at)}</li>
        ) : (
          <li key={it.key} className={`convo-msg ${it.kind === "customer" ? "from-customer" : it.ai ? "from-ai" : "from-person"}`}>
            <div className="meta"><strong>{it.kind === "customer" && it.who !== "Customer note" ? `Customer · ${it.who}` : it.who}</strong> · <span title={fmt(it.at)}>{ago(it.at)}</span></div>
            <p className="body">{it.text}</p>
          </li>
        ))}
      </ol>
      {t.live_chat && t.live_chat.messages.length > 0 && <LiveChat chat={t.live_chat} />}
      {children}
    </section>
  );
}
