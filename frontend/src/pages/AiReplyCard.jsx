import { useEffect, useState } from "react";
import { api } from "../api.js";
import { ago } from "../hooks.js";

/** True for a ticket the AI answered by itself: the reply was sent automatically (the ticket then waits for the customer or is resolved). */
export function aiAnswered(t) {
  return t.auto_reply_state === "sent";
}

/** Reads a JSON column the API sends as text; anything unreadable counts as the fallback. */
function parse(text, fallback) {
  try { return text ? JSON.parse(text) : fallback; } catch { return fallback; }
}

/** Writes seconds as m:ss (for the send countdown). */
export function clock(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Counts down from the seconds the server reported; restarts whenever the server sends a fresh number. */
export function useCountdown(seconds) {
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    setLeft(seconds);
    if (seconds == null) return undefined;
    const timer = setInterval(() => setLeft((n) => Math.max(0, n - 1)), 1000);
    return () => clearInterval(timer);
  }, [seconds]);
  return left;
}

/** Puts "Not sent automatically:" in front of a reason that lacks it, so every blocked ticket reads the same. */
export function blockedWords(reason) {
  const r = (reason || "The decision was not recorded").trim();
  return /^not sent automatically/i.test(r) ? r : `Not sent automatically: ${r}`;
}

/** The checks the AI reply went through, one line each, with a tick or a cross; the sentences come from the server. */
function Checks({ checks }) {
  if (!checks.length) return null;
  return (
    <ul className="ai-checks" aria-label="Checks">
      {checks.map((c) => <li key={c.key} className={c.passed ? "pass" : "fail"}>{c.text}</li>)}
    </ul>
  );
}

/** The ticket page's AI reply card: what the AI wrote, where it came from, the checks, and (while the reply is held) a countdown
 *  with Cancel and Edit for the assignee or lead. A ticket the AI did not reply to shows why in one line. Nothing is shown before the decision. */
export default function AiReplyCard({ t, canDecide, onChanged }) {
  const state = t.auto_reply_state;
  const left = useCountdown(state === "held" ? t.auto_reply_seconds_left : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const reply = (t.replies || []).find((r) => r.source === "ai" && ["held", "sending", "sent"].includes(r.status));
  const lastSent = (t.replies || []).find((r) => r.status === "sent");   // replies come newest first
  const lastSentByPerson = !!lastSent && lastSent.source !== "ai";
  const checks = parse(t.auto_reply_checks, []);
  const sources = parse(t.auto_reply_sources, []);
  const body = reply?.draft || t.auto_reply_text || "";

  if (!state || state === "checking") return null;

  // Runs one card action, then asks the page to reload; shows the server's reason when it refuses.
  const act = async (fn) => {
    setBusy(true);
    setError("");
    try { await fn(); setEditing(false); await onChanged(); } catch (e) { setError(e.message); }
    setBusy(false);
  };

  if (state === "blocked") {
    return (
      <section className="card ai-card" aria-label="AI reply">
        <h3>No automatic AI reply</h3>
        <p role="status">{blockedWords(t.auto_reply_reason)}</p>
        <details><summary className="meta">Checks</summary><Checks checks={checks} /></details>
      </section>
    );
  }
  if (state === "cancelled" || state === "edited" || state === "reopened") {
    const words = { cancelled: "The AI reply was cancelled, so nothing was sent automatically.",
      edited: "The AI reply was edited and is now a normal draft that a person approves.",
      reopened: lastSentByPerson ? "The customer asked for more help after our reply. A person now owns it."
        : "The AI answered this ticket and the customer asked for more help. A person now owns it." }[state];
    return (
      <section className="card ai-card" aria-label="AI reply">
        <h3>AI reply</h3>
        <p role="status">{words}</p>
        <details><summary className="meta">Checks and sources</summary><Checks checks={checks} />
          {sources.length > 0 && <p className="ai-meta">Sources: {sources.map((s) => s.title).join(", ")}</p>}</details>
      </section>
    );
  }

  const held = state === "held";
  const title = state === "sent" ? "Answered by AI" : held ? "AI reply waiting to be sent" : "AI reply ready";
  return (
    <section className="card ai-card" aria-label="AI reply">
      <h3>{title}</h3>
      {held && (
        <p role="timer" aria-live="off">Sending in <span className="ai-timer">{clock(left ?? 0)}</span>. Cancel or edit it before then.</p>
      )}
      {state === "sent" && <p className="meta">Sent automatically{reply?.decided_at ? ` ${ago(reply.decided_at)}` : ""}. The customer can ask for more help from their ticket.</p>}
      {editing ? (
        <>
          <textarea rows={7} aria-label="Edit AI reply" value={text} onChange={(e) => setText(e.target.value)} />
          <p className="meta">Saving turns it into a normal draft. It is not sent until you approve it.</p>
          <div className="actions">
            <button className="ok" disabled={busy || !text.trim()} onClick={() => act(() => api.editAutoReply(reply.id, text))}>Save as draft</button>
            <button disabled={busy} onClick={() => setEditing(false)}>Back</button>
          </div>
        </>
      ) : <p className="ai-text">{body}</p>}
      <div className="ai-meta">
        {sources.length > 0 && <span>Sources: {sources.map((s) => s.title).join(", ")}</span>}
        {t.auto_reply_confidence != null && <span>Read as a plain question: {Math.round(t.auto_reply_confidence * 100)}% sure</span>}
      </div>
      <Checks checks={checks} />
      {held && !editing && (
        <div className="actions">
          <button className="danger" disabled={busy || !canDecide || !reply} onClick={() => act(() => api.cancelAutoReply(reply.id))}>Cancel reply</button>
          <button disabled={busy || !canDecide || !reply} onClick={() => { setText(body); setEditing(true); }}>Edit</button>
        </div>
      )}
      {held && !canDecide && (
        <p className="meta" role="status">{t.assigned_to != null ? `Only ${t.assignee_name} or the ops lead can cancel or edit this reply.` : "Only the ops lead can cancel or edit this reply until someone is assigned."}</p>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

const ACTION_WORDS = { pause_plan: "Pause AI Pro", cancel_plan: "Cancel AI Pro", change_address: "Change delivery address", resend_invoice: "Resend invoice" };
const STATUS_WORDS = { proposed: "offered, waiting for the customer", confirmed: "confirmed by the customer", declined: "declined by the customer", expired: "offer expired", undone: "undone by the customer" };

/** The ticket page's read-only list of plan offers and what the customer did with them. Only the customer can confirm, so there are no buttons. */
export function CustomerActions({ t }) {
  const rows = t.customer_actions || [];
  if (!rows.length) return null;
  return (
    <section className="card ai-card" aria-label="Customer action">
      <h3>Customer action</h3>
      <ul className="ai-checks">
        {rows.map((a) => (
          <li key={a.id} className="pass">{ACTION_WORDS[a.kind] || a.kind}{a.order ? ` ${a.order}` : ""}: {STATUS_WORDS[a.status] || a.status}{a.decided_at ? ` · ${ago(a.decided_at)}` : ""}</li>
        ))}
      </ul>
      <p className="meta">The customer decides on Lumo; nobody on the team can confirm it for them. A new delivery address is typed by the customer on Lumo and is never shown here; an invoice copy goes only to the email on the customer's account.</p>
    </section>
  );
}
