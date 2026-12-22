import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";
import { when } from "./MyTickets.jsx";

const POLL_MS = 5000;

/** One ticket: the message, where it is now, every reply we sent, and "Still need help?" after an AI answer. Refreshes while waiting. */
export default function TicketDetail() {
  const { id } = useParams();
  const [t, setT] = useState(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.ticket(id).then(setT).catch((e) => setError(e.message)), [id]);
  useEffect(() => { load(); }, [load]);
  // A reply can arrive at any moment (an AI answer is sent after a short hold), so look again every few seconds until the ticket is resolved.
  useEffect(() => {
    if (!t || t.stage >= 4) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [t, load]);

  /** Asks the team to look again after an AI answer; the ticket goes back to a person. */
  async function reopen() {
    setBusy(true);
    setError("");
    try {
      setT(await api.reopen(id));
      setNote("Thanks. A person on our team will take it from here.");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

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
              {t.timeline.map((s) => <li key={s.label} className={s.at ? "done" : ""}><span>{s.label}</span>{s.at && <time dateTime={s.at}>{when(s.at)}</time>}</li>)}
            </ol>
            <section className="msg" aria-label="Your message">
              <p className="msg-h">You wrote</p>
              <p className="msg-b">{t.body}</p>
            </section>
            {t.replies.map((r, i) => (
              <section key={i} className="msg reply" aria-label="Reply from Lumo support">
                <p className="msg-h">{r.by_ai ? "Answered by Lumo AI support" : "Reply from the Lumo support team"} · {when(r.sent_at)}</p>
                <p className="msg-b">{r.text}</p>
              </section>
            ))}
            {t.replies.length === 0 && t.stage < 4 && <p className="hint" role="status">We're on it. A reply will appear here.</p>}
            {t.can_reopen && (
              <div className="cta-dark">
                <div><h2>Still need help?</h2><p>If this didn't answer your question, ask a person on our team to take a look.</p></div>
                <button type="button" className="pill p-lime" onClick={reopen} disabled={busy}>Still need help?</button>
              </div>
            )}
            {note && <p role="status" className="ok">{note}</p>}
          </>
        )}
      </main>
    </Shell>
  );
}
