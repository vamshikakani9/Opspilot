import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad } from "../hooks.js";

/** One on/off setting: a title, a plain explanation, the switch, and a line of facts below. */
export function SettingSwitch({ id, title, children, on, busy, onToggle, facts }) {
  return (
    <section className="card set-card" aria-labelledby={`${id}-h`}>
      <div className="set-row">
        <div>
          <h3 id={`${id}-h`}>{title}</h3>
          <p className="meta">{children}</p>
        </div>
        <button role="switch" aria-checked={on} aria-labelledby={`${id}-h`} className="set-switch" disabled={busy} onClick={onToggle}>{on ? "On" : "Off"}</button>
      </div>
      {facts && <ul className="set-facts">{facts.map((f) => <li key={f}>{f}</li>)}</ul>}
    </section>
  );
}

// What each customer action switch controls, in plain words (the facts under the title, then the paragraph).
const ACTION_TEXT = {
  order_status: {
    facts: ["The AI writes a short reply from the customer's own order only", "Delayed, lost or returned orders and refund wording go to a person", "Counts toward the customer's daily AI reply limit"],
    about: "When on, a customer who asks where their order is gets an automatic reply built from their own order's status, carrier, tracking number and expected date. The reply goes through the same checks, hold and cancel as any AI reply.",
  },
  password_reset: {
    facts: ["A fixed message that points to the Forgot password page", "The AI writes none of it and no email is sent from a ticket", "Goes through the same checks, hold and cancel as any AI reply"],
    about: "When on, a customer who asks to reset their password gets a short reply that tells them to use Forgot password on the Lumo sign-in page. The Forgot password page itself is always available to customers, whatever this switch says.",
  },
  plan_change: {
    facts: ["A fixed message; the customer confirms on Lumo, never the AI", "Only for one active AI Pro plan; refunds and complaints go to a person", "The customer can undo for 24 hours; the Account page works whatever this switch says"],
    about: "When on, a customer who asks to pause or cancel Lumo AI Pro gets a reply with a card on their ticket where they choose Pause for one month or Cancel at end of period and confirm. Nothing changes until they confirm. Customers can always do this themselves from the Account page.",
  },
  address_change: {
    facts: ["A fixed message; the customer types the address on Lumo with their password", "Only for an order that has not shipped; the address never reaches the AI or this screen", "The customer can undo for 24 hours; the Orders page works whatever this switch says"],
    about: "When on, a customer who asks to change the delivery address of an order that has not shipped gets a reply that points to a form on Lumo. Nothing changes until they type the address and confirm with their password. Customers can always do this themselves from the Orders page.",
  },
  warranty_lookup: {
    facts: ["A fixed reply from the customer's own orders; the AI writes no date", "Read-only: no order is changed, nothing is sent from the lookup", "Damage, lost or returned orders and an ended warranty go to a person"],
    about: "When on, a customer who asks whether their glasses are still under warranty, in a ticket or in the live chat, gets the delivery date and the date the 1-year limited warranty ends, worked out from their own orders. A warranty that has not started yet says it starts on delivery. A customer with no order, or a message about drops or water damage, is passed to a person. This switch is off until you turn it on; the Warranty until line on the customer's Orders page does not depend on it.",
  },
  photo_check: {
    facts: ["The AI describes a customer's photo of damaged glasses; a person confirms every assessment", "The customer reply is built from fixed wording and never says a claim is denied", "3 photo checks per customer per day; needs live chat on"],
    about: "When on, a customer can attach a photo of damaged glasses in the live chat or when raising a ticket. The AI describes the damage, judges whether it looks like a manufacturing defect, and checks the warranty with the existing lookup. In the chat the customer then sees the findings and a Create a ticket button; on a ticket the reply is a draft that a person approves. The assignee or the ops lead confirms or overrides the assessment on the ticket page; that records a decision only and never refunds or replaces anything. Photos are saved on the server, resized and stripped of metadata; the AI looks only if the customer ticks the consent box.",
  },
  invoice_resend: {
    facts: ["A fixed message; the customer confirms on Lumo and nothing is sent until then", "The copy goes only to the email on the customer's account, never to one typed in a ticket", "Amount, tax or detail questions, refunds and disputes go to a person; the Account page works whatever this switch says"],
    about: "When on, a customer who asks for a copy of one of their invoices gets a reply that points to a Send me a copy button on Lumo. The invoice is found by code from the customer's own invoices. Customers can always ask for a copy themselves from the Account page.",
  },
};

/** The ops lead's Settings page: the AI auto-reply and auto-draft switches. Changes are audited by the server. */
export default function Settings() {
  const { data: s, error, reload } = useLoad(() => api.autoReplySettings(), [], 15000);
  const { data: d, reload: reloadDraft } = useLoad(() => api.autoDraftSettings(), [], 15000);
  const { data: f, reload: reloadFollow } = useLoad(() => api.reopenFollowupSettings(), [], 15000);
  const { data: rv, reload: reloadReviewer } = useLoad(() => api.reviewerSettings(), [], 15000);
  const { data: bi, reload: reloadBilling } = useLoad(() => api.billingInfoSettings(), [], 15000);
  const { data: lc, reload: reloadLiveChat } = useLoad(() => api.liveChatSettings(), [], 15000);
  const { data: actions, reload: reloadActions } = useLoad(() => api.actionSettings(), [], 15000);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");

  // Runs one switch change and reports the result in words; `then` reloads the setting that changed.
  const change = async (call, message, then) => {
    setBusy(true);
    setProblem("");
    setNote("");
    try { await call(); setNote(message); await then(); } catch (e) { setProblem(e.message); }
    setBusy(false);
  };

  // Flips auto-reply; turning it off cancels replies that are waiting to be sent, so the lead is asked first when there are any.
  const toggle = async () => {
    const turningOff = s.enabled;
    if (turningOff && s.today.held_now > 0 && !window.confirm(`${s.today.held_now} AI repl${s.today.held_now === 1 ? "y is" : "ies are"} waiting to be sent. Turning auto-reply off cancels them. Continue?`)) return;
    await change(() => api.setAutoReply(!s.enabled), turningOff ? "Auto-reply is off. Waiting replies were cancelled." : "Auto-reply is on.", reload);
  };

  // Flips auto-draft; drafts that already exist stay.
  const toggleDraft = () => change(() => api.setAutoDraft(!d.enabled), d.enabled ? "Auto-draft is off." : "Auto-draft is on.", reloadDraft);

  // Flips the general billing and account answers; it applies from the next ticket.
  const toggleBilling = () => change(() => api.setBillingInfo(!bi.enabled), bi.enabled ? "AI answers to general billing and account questions are off." : "AI answers to general billing and account questions are on.", reloadBilling);
  // Flips live chat on the Lumo website; it applies from the next chat message and chats already started stay.
  const toggleLiveChat = () => change(() => api.setLiveChat(!lc.enabled), lc.enabled ? "Live chat on Lumo is off." : "Live chat on Lumo is on.", reloadLiveChat);
  // Flips the AI reviewer; it applies from the next reply, replies already held or sent stay.
  const toggleReviewer = () => change(() => api.setReviewer(!rv.enabled), rv.enabled ? "AI reviewer is off." : "AI reviewer is on.", reloadReviewer);

  // Flips the AI follow-up after a reopen; replies already held or sent stay.
  const toggleFollow = () => change(() => api.setReopenFollowup(!f.enabled), f.enabled ? "AI follow-up after a reopen is off." : "AI follow-up after a reopen is on.", reloadFollow);
  // Flips one customer action switch (it controls only what the AI may do; the customer's own pages stay available).
  const toggleAction = (name, a) => change(() => api.setActionSwitch(name, !a.enabled), `${a.title} is ${a.enabled ? "off" : "on"}.`, reloadActions);

  return (
    <main>
      <PageHeader title="Settings" subtitle="Switches only the ops lead can change. Every change is written to the audit log." />
      {error && !s && <p className="error" role="alert">{error}</p>}
      {!s && !error && <p className="meta" role="status">Loading…</p>}
      {s && (
        <SettingSwitch id="auto-reply" title="AI auto-reply" on={s.enabled} busy={busy} onToggle={toggle}
          facts={[`Needs ${Math.round(s.threshold * 100)}% confidence that it is a plain question`, (s.hold_minutes === 0 ? "Sent straight away" : `Held ${s.hold_minutes} min before sending`),
            `At most ${s.per_customer_limit} per customer per day`, `Today: ${s.today.eligible} ready, ${s.today.held} held, ${s.today.sent} sent`]}>
          When on, a simple question from a customer (nothing about money, accounts or complaints) is answered by the AI from the help documents.{" "}
          {s.hold_minutes === 0 ? "Once every check passes, the reply is sent straight away. When off, a person writes every reply."
            : "The reply waits a few minutes so the assignee or you can cancel or edit it, then it is sent automatically. When off, a person writes every reply."}
        </SettingSwitch>
      )}
      {rv && (
        <SettingSwitch id="reviewer" title="AI reviewer checks every auto-reply before it is sent" on={rv.enabled} busy={busy} onToggle={toggleReviewer}
          facts={["A second, independent AI reads the reply before it goes out", "If it is not sure, a person gets the ticket with the draft ready", "Uses one extra short AI call per auto-reply"]}>
          When on, every reply written by the AI is checked against the help documents and the rules (no promises, no internal details, a polite tone) before it is sent.
          When off, auto-replies are sent after the usual checks only. Fixed replies (self-service requests and off-topic messages) are never reviewed.
        </SettingSwitch>
      )}
      {bi && (
        <SettingSwitch id="billing-info" title="AI answers general billing and account questions" on={bi.enabled} busy={busy} onToggle={toggleBilling}
          facts={[`Needs ${Math.round(bi.threshold * 100)}% confidence that it is a plain question`, "Only questions about how things work, never about the customer's own payment", "Every reply is checked by the AI reviewer first"]}>
          When on, a general question about prices, plans, payment methods or how to change a setting is answered by the AI from the help documents.
          Anything about a refund, a charge, an invoice, a dispute or a locked or hacked account always goes to a person. This works together with AI auto-reply, which must also be on. When off, a person answers every billing and account ticket.
        </SettingSwitch>
      )}
      {lc && (
        <SettingSwitch id="live-chat" title="Live chat on Lumo" on={lc.enabled} busy={busy} onToggle={toggleLiveChat}
          facts={["A chat bubble for signed-in customers on the Lumo website", "Same help documents, safety checks and AI reviewer as AI auto-reply", "Anything it cannot answer is offered to a person as a ticket with the chat attached"]}>
          When on, a signed-in customer can ask a question in a chat on Lumo and get an answer from the AI within seconds. Money, upset customers, questions about their own account,
          low confidence and anything the reviewer holds are never answered by the AI: the customer can press Create a ticket, which creates a normal ticket with the whole chat.
          This only works while AI auto-reply is on. When off, the chat bubble is hidden.
        </SettingSwitch>
      )}
      {d && (
        <SettingSwitch id="auto-draft" title="Auto-draft replies" on={d.enabled} busy={busy} onToggle={toggleDraft}
          facts={["Only for tickets a person must answer", "Never sent: the assignee or you approve it", "Skipped when the daily AI cost limit is reached"]}>
          When on, the AI writes a draft reply for every new ticket that needs a person, so it is ready when the assignee opens it.
          Nothing is sent until the assignee or you press Approve. When off, drafts are made only with the Draft reply button.
        </SettingSwitch>
      )}
      {f && (
        <SettingSwitch id="reopen-followup" title="AI follow-up after a reopen" on={f.enabled} busy={busy} onToggle={toggleFollow}
          facts={["Only the first reopen of a ticket", "Only a new plain question, through every auto-reply check", "At most one follow-up per ticket"]}>
          When on, a customer who says "No, I still need help" and asks a new plain question can get one more AI reply, held and sent like any auto-reply.
          When off, or for a second reopen or any failed check, a person takes over with a draft that never sends itself.
        </SettingSwitch>
      )}
      {actions && Object.entries(actions).map(([name, a]) => (
        <SettingSwitch key={name} id={`action-${name}`} title={a.title} on={a.enabled} busy={busy} onToggle={() => toggleAction(name, a)}
          facts={(ACTION_TEXT[name] || {}).facts}>
          {(ACTION_TEXT[name] || {}).about}
        </SettingSwitch>
      ))}
      {problem && <p className="error" role="alert">{problem}</p>}
      {note && <p className="meta" role="status">{note}</p>}
    </main>
  );
}
