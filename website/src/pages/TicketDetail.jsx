import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";
import { day } from "./Orders.jsx";
import { when } from "./MyTickets.jsx";
import { AddressForm, AddressUndo } from "./AddressForm.jsx";
import { InvoiceSend } from "./InvoiceSend.jsx";
import { PlanChoice, UndoNote } from "./PlanChoice.jsx";

const POLL_MS = 5000;

const REPLY_FOOTER = /\s*Not quite right\? Use the buttons below your reply\.\s*$/;

/** Orders the conversation by time: the customer's message, each reply we sent and each note they wrote when asking for more help.
 *  The "buttons below your reply" line is dropped once the ticket is solved or closed, because the buttons are gone. */
export function thread(t) {
  const done = t.status === "Solved" || t.status === "Closed";
  const items = [{ key: "msg", mine: true, text: t.body, at: t.created_at }];
  t.replies.forEach((r, i) => items.push({
    key: `r${i}`, mine: false, who: "Lumo Support team", aiNote: r.ai_note,
    text: done ? r.text.replace(REPLY_FOOTER, "") : r.text, at: r.sent_at,
  }));
  (t.notes || []).forEach((n, i) => items.push({ key: `note${i}`, mine: true, text: n.text, at: n.at }));
  const time = (x) => (x.at ? new Date(x.at).getTime() : Infinity);
  return items.map((x, i) => ({ ...x, i })).sort((a, b) => time(a) - time(b) || a.i - b.i);
}

/** Formats a length of time in seconds as "N minutes", "N hours" or "N days" for the closed message. */
export function spanWords(seconds) {
  const m = Math.max(1, Math.round(seconds / 60));
  if (m < 120) return `${m} minute${m === 1 ? "" : "s"}`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h} hours`;
  return `${Math.round(h / 24)} days`;
}

/** Counts down from the server's seconds left and returns "m:ss"; null when there is nothing to count. */
function useCountdown(seconds) {
  const [left, setLeft] = useState(seconds);
  useEffect(() => { setLeft(seconds); }, [seconds]);
  useEffect(() => {
    if (left == null) return undefined;
    const timer = setInterval(() => setLeft((v) => (v == null ? v : Math.max(0, v - 1))), 1000);
    return () => clearInterval(timer);
  }, [seconds]); // eslint-disable-line react-hooks/exhaustive-deps
  if (left == null) return null;
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
}

/** The "Your AI Pro plan" card on a ticket: the offer to pause or cancel, or what happened to it. Only the customer's click changes the plan. */
function PlanCard({ card, busy, step }) {
  const { status, plan } = card;
  return (
    <section className="confirm-card" aria-label="Your AI Pro plan">
      <h2>Your AI Pro plan</h2>
      {status === "proposed" && card.can_confirm && (
        <>
          <p>{plan ? `${plan.plan_label}${plan.renews_at ? `, renews on ${day(plan.renews_at)}` : ""}.` : ""} Nothing changes until you confirm.</p>
          <PlanChoice plan={plan} highlight={card.highlight} busy={busy} onConfirm={(c) => step(() => api.confirmAction(card.id, c))} onDecline={() => step(() => api.declineAction(card.id))} />
        </>
      )}
      {status === "proposed" && !card.can_confirm && <p className="hint">This offer no longer applies because your plan has changed. You can manage it from your <Link to="/account">account page</Link>.</p>}
      {status === "confirmed" && <UndoNote action={card} plan={plan} busy={busy} onUndo={() => step(() => api.undoAction(card.id))} />}
      {status === "declined" && <p className="hint">You chose to keep your plan as it is. You can change it any time from your <Link to="/account">account page</Link>.</p>}
      {status === "undone" && <p role="status" className="ok">Undone: your plan is active again.</p>}
      {status === "expired" && <p className="hint">This offer has expired. You can still pause or cancel from your <Link to="/account">account page</Link>.</p>}
    </section>
  );
}

/** The "Delivery address" card on a ticket: the offer to change an unshipped order's address, or what happened to it. Only the customer's click and password change it. */
function AddressCard({ card, busy, step }) {
  const { status, order_number: order } = card;
  return (
    <section className="confirm-card" aria-label="Your delivery address">
      <h2>Your delivery address</h2>
      {status === "proposed" && card.can_confirm && (
        <>
          <p>You can change the delivery address of {order} yourself while it has not shipped. Please type it here, not in the ticket. Nothing changes until you confirm.</p>
          <AddressForm order={order} busy={busy} onCancel={() => step(() => api.declineAddress(card.id))} onSubmit={(v) => step(() => api.confirmAddress(card.id, v))} />
        </>
      )}
      {status === "proposed" && !card.can_confirm && <p className="hint">This offer no longer applies, for example because the order has shipped. If you still need help, please <Link to="/tickets/new">raise a ticket</Link>.</p>}
      {status === "confirmed" && <AddressUndo order={order} undoUntil={card.undo_until} busy={busy} onUndo={() => step(() => api.undoAddress(card.id))} />}
      {status === "declined" && <p className="hint">You chose to keep the delivery address as it is.</p>}
      {status === "undone" && <p role="status" className="ok">Undone: the previous delivery address of {order} is back.</p>}
      {status === "expired" && <p className="hint">This offer has expired. You can still change the address from your <Link to="/orders">orders page</Link> while the order has not shipped.</p>}
    </section>
  );
}

/** The "Your invoice" card on a ticket: the offer to email a copy to the account address, or what happened to it. Only the customer's click sends it. */
function InvoiceCard({ card, busy, step }) {
  const { status, invoice_number: number } = card;
  return (
    <section className="confirm-card" aria-label="Your invoice">
      <h2>Your invoice</h2>
      {status === "proposed" && card.can_confirm && (
        <>
          <p>We can email a copy of {number} to the address on your account. Nothing is sent until you confirm.</p>
          <InvoiceSend number={number} emailHint={card.email_hint} busy={busy} onConfirm={() => step(() => api.confirmInvoice(card.id))} />
          <button type="button" className="pill p-ink" disabled={busy} onClick={() => step(() => api.declineInvoice(card.id))}>Not now</button>
        </>
      )}
      {status === "proposed" && !card.can_confirm && <p className="hint">This offer no longer applies. You can ask for a copy from your <Link to="/account">account page</Link>, or <Link to="/tickets/new">raise a ticket</Link>.</p>}
      {status === "confirmed" && <p role="status" className="ok">A copy of {number} was sent to {card.email_hint}.</p>}
      {status === "declined" && <p className="hint">You chose not to receive a copy. You can ask for one any time from your <Link to="/account">account page</Link>.</p>}
      {status === "expired" && <p className="hint">This offer has expired. You can still ask for a copy from your <Link to="/account">account page</Link>.</p>}
    </section>
  );
}

/** One ticket: the message, where it is now, every reply, and, after a reply, "Did this solve your problem?". Refreshes while open. */
export default function TicketDetail() {
  const { id } = useParams();
  const [t, setT] = useState(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [note, setNote] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const left = useCountdown(t ? t.closes_in_seconds : null);

  const load = useCallback(() => api.ticket(id).then(setT).catch((e) => setError(e.message)), [id]);
  useEffect(() => { load(); }, [load]);
  // A reply can arrive at any moment (an AI answer is sent after a short hold), so look again every few seconds until the ticket is solved or closed.
  useEffect(() => {
    if (!t || t.stage >= 4) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [t, load]);

  /** Runs one answer button (confirm or reopen), shows the new ticket and a clear confirmation, or the error. */
  async function answer(call, done) {
    setBusy(true);
    setError("");
    try {
      setT(await call());
      setMessage(done);
      setAsking(false);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  /** Runs one answer on the plan card (confirm, decline or undo), then reloads the ticket; shows the server's reason on failure. */
  async function planStep(call) {
    setBusy(true);
    setError("");
    try { await call(); await load(); return true; } catch (e) { setError(e.message); return false; } finally { setBusy(false); }
  }
  const solved = () => answer(() => api.confirm(id), "Great, we've marked this as solved. Thanks for letting us know.");
  const reopen = () => answer(() => api.reopen(id, note.trim()), "Thanks, we're looking at your question.");

  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <p><Link to="/tickets" className="back">← My tickets</Link></p>
        {error && <p role="alert" className="err">{error}</p>}
        {!t && !error && <p role="status">Loading…</p>}
        {t && (
          <>
            <h1 className="h-ticket">{t.subject}</h1>
            <p className="art-meta">Ticket #{t.id} · {t.team} · <span className={`t-status s${t.stage}`}>{t.status}</span></p>
            <ol className="timeline" aria-label="Progress">
              {t.timeline.map((s) => {
                const label = s.label === "Solved" && t.status === "Closed" ? "Closed" : s.label;   // an automatically closed ticket was not solved by anyone
                return <li key={s.label} className={s.at ? "done" : ""}><span>{label}</span>{s.at && <time dateTime={s.at}>{when(s.at)}</time>}</li>;
              })}
            </ol>
            <div className="thread" role="log" aria-label="Conversation">
              {thread(t).map((m) => (
                <section key={m.key} className={`bubble ${m.mine ? "me" : "them"}`} aria-label={m.mine ? "You" : m.who}>
                  <p className="msg-h">{m.mine ? "You" : m.who}{m.at ? ` · ${when(m.at)}` : ""}</p>
                  <p className="msg-b">{m.mine && m.key.startsWith("note") ? `You wrote: ${m.text}` : m.text}</p>
                  {m.aiNote && <p className="ai-note">Answered instantly by our AI assistant</p>}
                </section>
              ))}
            </div>
            {t.replies.length === 0 && t.stage < 4 && <p className="hint" role="status">{t.pending_message || "We're on it. A reply will appear here."}</p>}
            {t.plan_card && <PlanCard card={t.plan_card} busy={busy} step={planStep} />}
            {t.address_card && <AddressCard card={t.address_card} busy={busy} step={planStep} />}
            {t.invoice_card && <InvoiceCard card={t.invoice_card} busy={busy} step={planStep} />}
            {t.can_confirm && (
              <section className="confirm-card" aria-label="Did this solve your problem?">
                <h2>Did this solve your problem?</h2>
                {left && <p className="hint countdown">If we don't hear back, this ticket closes automatically in {left}.</p>}
                <div className="confirm-row">
                  <button type="button" className="pill p-lime" onClick={solved} disabled={busy}>Yes, solved</button>
                  <button type="button" className="pill p-ink" onClick={() => setAsking(true)} disabled={busy}>No, I still need help</button>
                </div>
                {asking && (
                  <>
                    <label htmlFor="still">What's still not working? (optional)</label>
                    <textarea id="still" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
                    <div><button type="button" className="pill p-lime" onClick={reopen} disabled={busy}>Send to our team</button></div>
                  </>
                )}
              </section>
            )}
            {!t.can_confirm && t.status === "Closed" && (
              <div className="cta-dark">
                <div>
                  <h2>This ticket was closed</h2>
                  <p>Closed after {spanWords(t.closed_after_seconds || 0)} with no reply.{t.can_reopen ? " Still need help? You can reopen it." : ""}</p>
                </div>
                {t.can_reopen && <button type="button" className="pill p-lime" onClick={() => setAsking(true)} disabled={busy}>Reopen this ticket</button>}
              </div>
            )}
            {!t.can_confirm && t.status === "Solved" && t.can_reopen && (
              <p className="hint"><button type="button" className="linklike" onClick={() => setAsking(true)} disabled={busy}>Not solved after all? Reopen this ticket</button></p>
            )}
            {!t.can_confirm && t.can_reopen && asking && (
              <section className="confirm-card" aria-label="Reopen this ticket">
                <label htmlFor="still2">What's still not working? (optional)</label>
                <textarea id="still2" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
                <div><button type="button" className="pill p-lime" onClick={reopen} disabled={busy}>Send to our team</button></div>
              </section>
            )}
            {message && <p role="status" className="ok">{message}</p>}
          </>
        )}
      </main>
    </Shell>
  );
}
