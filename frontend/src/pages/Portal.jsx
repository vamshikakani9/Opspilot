import { useState } from "react";
import { api } from "../api.js";
import { ago, useLoad } from "../hooks.js";

const MAX_FILES = 5;
const MAX_SUBJECT = 120;
const MAX_BODY = 4000;
const MIN_BODY = 10;
const POLL_MS = 20000;
const STEPS = ["Received", "With our team", "Replied", "Resolved"];

/** Formats a server time (ISO, UTC) in the browser's local time, or "" when there is none. */
function when(iso) {
  return iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
}

/** Writes the daily-limit message with the reset time in the browser's local time ("after 5:30 AM", plus "tomorrow" if needed). */
export function limitMessage(resetsAt) {
  const d = new Date(resetsAt);
  if (Number.isNaN(d.getTime())) return "You've reached today's limit of 10 tickets. Please try again tomorrow.";
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const sameDay = d.toDateString() === new Date().toDateString();
  return `You've reached today's limit of 10 tickets. You can raise more tickets after ${time}${sameDay ? "" : " tomorrow"}.`;
}

/** A coloured pill with the customer-facing status; the dot pulses only for "Received". */
function Pill({ stage, children }) {
  return <span className={`portal-pill s${stage}`}><span className="portal-dot" aria-hidden="true" />{children}</span>;
}

/** The four-bar progress strip on a ticket card. */
function Bars({ stage, label }) {
  return (
    <div className="portal-bars" role="img" aria-label={`Progress: ${label}`}>
      {[1, 2, 3, 4].map((n) => <span key={n} className={stage >= n ? (n === 4 ? "done" : "on") : ""} />)}
    </div>
  );
}

/** Picks the updates-strip wording from the tickets' real states: new replies, tickets still open, all resolved, or none.
 *  Only the new-reply state has a button; raising a ticket is already covered by the primary button and the nav. */
export function updatesStory(tickets) {
  const replied = tickets.filter((t) => t.stage === 3);
  const open = tickets.filter((t) => t.stage < 3);
  if (replied.length) return { text: `You have ${replied.length} new ${replied.length === 1 ? "reply" : "replies"}.`, action: "read", openId: replied[0].id };
  if (open.length) return { text: `${open.length} ticket${open.length === 1 ? " is" : "s are"} with our team. We'll show replies here.` };
  if (tickets.length) return { text: "All your tickets are resolved. Need anything else?" };
  return { text: "You haven't raised any tickets yet." };
}

/** The My tickets page: a greeting, an updates strip from real ticket states, and one card per ticket. */
function List({ first, onNew, onOpen }) {
  const { data: tickets, error } = useLoad(() => api.portalTickets(), [], POLL_MS);
  if (error) return <p className="portal-alert" role="alert">{error}</p>;
  if (!tickets) return <p className="meta" role="status">Loading your tickets…</p>;
  const story = updatesStory(tickets);
  return (
    <>
      <div className="portal-title">
        <div><p className="portal-hello">Hello, {first}</p><h1>Your support tickets</h1></div>
        <button type="button" className="portal-primary" onClick={onNew}>+ Raise a ticket</button>
      </div>
      <section className="portal-updates" aria-label="Updates">
        <p>{story.text}</p>
        {story.action === "read" && <button type="button" className="portal-ghost" onClick={() => onOpen(story.openId)}>Read the reply</button>}
      </section>
      {tickets.length > 0 && (
        <div className="portal-grid">
          {tickets.map((t) => (
            <article key={t.id} className={`portal-card${t.stage === 3 ? " replied" : ""}`}>
              <div className="portal-row"><span className="meta">#{t.id}</span><Pill stage={t.stage}>{t.status}</Pill></div>
              <h2>{t.subject}</h2>
              <p className="meta">{t.team} · updated {ago(t.updated_at)}</p>
              <Bars stage={t.stage} label={t.status} />
              <button type="button" className="portal-ghost" onClick={() => onOpen(t.id)}>View ticket</button>
            </article>
          ))}
        </div>
      )}
      <p className="meta">Status steps: {STEPS.join(" → ")}.</p>
    </>
  );
}

/** The Raise a ticket page: subject, message, optional files with the customer's own consent tick, and friendly errors. */
function Raise({ onBack, onSent }) {
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [files, setFiles] = useState([]);
  const [allowAi, setAllowAi] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const { data: limit } = useLoad(() => api.portalLimit(), []);
  // Adds chosen or dropped files to the list (up to the maximum is checked on send), so each can be removed on its own.
  const addFiles = (picked) => setFiles((cur) => [...cur, ...picked]);
  const submit = async (e) => {
    e.preventDefault();
    if (!subject.trim()) return setError("Add a short subject so we can find your ticket later.");
    if (body.trim().length < MIN_BODY) return setError(`Tell us a little more (at least ${MIN_BODY} characters).`);
    if (files.length > MAX_FILES) return setError(`You can attach at most ${MAX_FILES} files.`);
    const form = new FormData();
    form.append("subject", subject);
    form.append("body", body);
    form.append("allow_ai", allowAi ? "true" : "false");
    files.forEach((f) => form.append("files", f));
    setBusy(true);
    setError("");
    try {
      onSent(await api.portalCreate(form));
    } catch (x) {
      setError(x.status === 429 ? limitMessage(x.resetsAt) : x.message);
      setBusy(false);
    }
  };
  return (
    <>
      <div>
        <button type="button" className="portal-link" onClick={onBack}>← My tickets</button>
        <h1>Raise a ticket</h1>
        <p className="portal-lead">Tell us what's wrong in your own words. We'll send it to the right team automatically.</p>
      </div>
      <div className="portal-split">
        <form className="portal-form" onSubmit={submit} noValidate>
          {error && <div className="portal-alert" role="alert">{error}</div>}
          <label htmlFor="portal-subject">Subject</label>
          <input id="portal-subject" type="text" maxLength={MAX_SUBJECT} placeholder="e.g. Charged twice for my invoice" value={subject} onChange={(e) => setSubject(e.target.value)} />
          <label htmlFor="portal-body">What happened?</label>
          <textarea id="portal-body" rows={7} maxLength={MAX_BODY} aria-describedby="portal-body-help" placeholder="Include order or invoice numbers and what you've already tried." value={body} onChange={(e) => setBody(e.target.value)} />
          <span id="portal-body-help" className="portal-help"><span>Please don't include passwords or full card numbers.</span><span>{body.length} / {MAX_BODY}</span></span>
          <label htmlFor="portal-files">Attachments (optional)</label>
          <label htmlFor="portal-files" className={`portal-drop${dragging ? " over" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles([...e.dataTransfer.files]); }}>
            <input id="portal-files" className="portal-drop-input" type="file" multiple accept="image/png,image/jpeg,image/webp,image/gif,application/pdf"
              onChange={(e) => { addFiles([...e.target.files]); e.target.value = ""; }} />
            <strong>Add screenshots or PDFs</strong>
            <span>PNG, JPEG, GIF, WebP or PDF · up to {MAX_FILES} files</span>
          </label>
          {files.length > 0 && (
            <ul className="portal-files" aria-label="Chosen files">
              {files.map((f, i) => (
                <li key={`${f.name}-${i}`}>
                  <span>{f.name} <span className="meta">· {Math.max(1, Math.round(f.size / 1024))} KB</span></span>
                  <button type="button" className="portal-ghost" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, k) => k !== i))}>Remove</button>
                </li>
              ))}
            </ul>
          )}
          {files.length > 0 && (
            <label className="portal-check">
              <input type="checkbox" checked={allowAi} onChange={(e) => setAllowAi(e.target.checked)} />
              Let our AI assistant read {files.length === 1 ? "this file" : "these files"}. Pictures can't be hidden, so only tick this if they show nothing private.
            </label>
          )}
          <button type="submit" className="portal-primary" disabled={busy}>{busy ? "Sending…" : "Send ticket"}</button>
          {limit && limit.remaining <= 3 && (
            <p className="meta" role="status">{limit.remaining === 0 ? limitMessage(limit.resets_at) : `You can raise ${limit.remaining} more ticket${limit.remaining === 1 ? "" : "s"} today.`}</p>
          )}
        </form>
        <aside className="portal-aside">
          <div className="portal-box">
            <h2>What happens next</h2>
            <ol><li>We receive your ticket instantly.</li><li>It's routed to the right specialist team.</li><li>A team member reviews every reply before it's sent.</li></ol>
          </div>
          <div className="portal-note"><strong>Your privacy:</strong> card numbers, emails and phone numbers are hidden before our assistant reads your message.</div>
        </aside>
      </div>
    </>
  );
}

/** One ticket: status, the four-step timeline, the customer's message, replies a person approved, and their files. */
function View({ id, justSent, onBack }) {
  const { data: t, error } = useLoad(() => api.portalTicket(id), [id], POLL_MS);
  if (error) return <><button type="button" className="portal-link" onClick={onBack}>← My tickets</button><p className="portal-alert" role="alert">{error}</p></>;
  if (!t) return <p className="meta" role="status">Loading…</p>;
  return (
    <>
      <div>
        <button type="button" className="portal-link" onClick={onBack}>← My tickets</button>
        <div className="portal-row wrap"><h1 className="small">{t.subject}</h1><Pill stage={t.stage}>{t.status}</Pill></div>
        <p className="portal-lead">#{t.id} · {t.team} · opened {when(t.created_at)}</p>
      </div>
      {justSent && (
        <div className="portal-sent" role="status">
          {t.stage === 1 ? `Ticket #${t.id} received. We're sending it to the right team now…` : `Ticket #${t.id} is with our ${t.team}. A team member will review the reply before it's sent.`}
        </div>
      )}
      <ol className="portal-steps" aria-label="Ticket progress">
        {t.timeline.map((s, i) => (
          <li key={s.label} className={s.at ? "done" : ""}>
            <span className={`bar${i === 3 && s.at ? " last" : ""}`} />
            <span className={`label${t.stage === i + 1 ? " now" : ""}`}>{s.at ? "✓" : "○"} {s.label}</span>
            {s.at && <span className="meta">{when(s.at)}</span>}
          </li>
        ))}
      </ol>
      <section className="portal-convo" aria-label="Conversation">
        <div className="portal-bubble me"><div className="meta">You · {when(t.created_at)}</div><span className="pre">{t.body}</span></div>
        {t.replies.map((r) => (
          <div key={r.sent_at} className="portal-bubble them"><div className="meta">Support · {t.team} · {when(r.sent_at)}</div><span className="pre">{r.text}</span></div>
        ))}
        {t.replies.length === 0 && t.stage < 3 && <div className="portal-waiting">Our team is reviewing your ticket. You'll see the reply here.</div>}
      </section>
      {t.attachments.length > 0 && (
        <section className="portal-box" aria-label="Your files">
          <h2>Your files</h2>
          <ul>{t.attachments.map((a) => (
            <li key={a.id}><a href={`/api/portal/attachments/${a.id}`} target="_blank" rel="noreferrer">{a.filename}</a> <span className="meta">· {Math.max(1, Math.round(a.size_bytes / 1024))} KB</span></li>
          ))}</ul>
        </section>
      )}
    </>
  );
}

/** The signed-in customer's whole app: header with name and Sign out, then My tickets, Raise a ticket or a ticket. */
export default function Portal({ user, onSignOut }) {
  const [screen, setScreen] = useState({ name: "list" });
  const first = user.display_name.split(/\s+/)[0];
  const initials = user.display_name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const go = (name, extra = {}) => setScreen({ name, ...extra });
  return (
    <div className="portal">
      <header className="portal-head">
        <div className="portal-brand">
          <svg width="36" height="36" viewBox="0 0 44 44" aria-hidden="true"><rect width="44" height="44" rx="12" fill="#5B3DF5" /><circle cx="20" cy="22" r="9" fill="none" stroke="#fff" strokeWidth="3.2" /><path d="M27 15l7-5M30 10h4v4" stroke="#C4B8FF" strokeWidth="2.6" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
          <div><div className="name">OpsPilot Support</div><div className="meta">Customer portal</div></div>
        </div>
        <nav aria-label="Main">
          <button type="button" aria-current={screen.name === "list" ? "page" : undefined} className={screen.name === "list" ? "on" : ""} onClick={() => go("list")}>My tickets</button>
          <button type="button" aria-current={screen.name === "new" ? "page" : undefined} className={screen.name === "new" ? "on" : ""} onClick={() => go("new")}>Raise a ticket</button>
        </nav>
        <div className="portal-user">
          <span className="portal-avatar" aria-hidden="true">{initials}</span>
          <span><strong>{user.display_name}</strong><span className="meta">Customer</span></span>
          <button type="button" className="portal-ghost" onClick={onSignOut}>Sign out</button>
        </div>
      </header>
      <main>
        {screen.name === "list" && <List first={first} onNew={() => go("new")} onOpen={(id) => go("view", { id })} />}
        {screen.name === "new" && <Raise onBack={() => go("list")} onSent={(t) => go("view", { id: t.id, justSent: true })} />}
        {screen.name === "view" && <View id={screen.id} justSent={screen.justSent} onBack={() => go("list")} />}
      </main>
    </div>
  );
}
