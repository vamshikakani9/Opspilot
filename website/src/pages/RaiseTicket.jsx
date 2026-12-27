import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import { suggest, TOPICS } from "../content.js";
import Shell from "../Shell.jsx";

/** Builds the ticket text from the description plus the optional order number, so the support team sees it (the category is sent as its own field). */
export function composeBody(description, orderNumber) {
  const extra = [orderNumber.trim() && `Order number: ${orderNumber.trim()}`].filter(Boolean);
  return extra.length ? `${description.trim()}\n\n${extra.join("\n")}` : description.trim();
}

/** The ticket form (sign-in required): subject, description, optional order number and category; then a confirmation with the number. */
export default function RaiseTicket() {
  const [f, setF] = useState({ subject: "", description: "", order: "", topic: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const [hints, setHints] = useState([]);
  // After 3 or more characters of the subject, wait a moment and then offer up to 3 matching help guides (local search, no AI call).
  useEffect(() => {
    const timer = setTimeout(() => setHints(suggest(f.subject)), 300);
    return () => clearTimeout(timer);
  }, [f.subject]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  /** Checks the lengths the API will check, then raises the ticket. */
  async function submit(e) {
    e.preventDefault();
    setError("");
    if (!f.subject.trim()) return setError("Add a short subject so we can find your ticket later.");
    if (f.description.trim().length < 10) return setError("Tell us a little more (at least 10 characters).");
    setBusy(true);
    try {
      setDone(await api.createTicket({ subject: f.subject.trim(), body: composeBody(f.description, f.order), category: f.topic }));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Shell theme="light">
        <main className="wrap narrow">
          <h1 className="h-page">We've got <span className="ser">your ticket.</span></h1>
          <div className="card confirm" role="status">
            <p className="ticket-no">Ticket #{done.id}</p>
            <p>{done.subject}</p>
            <p className="hint">Common requests such as order status, password, plan changes, address and invoices are handled straight away. Anything else goes to our team. You can follow it in My tickets.</p>
            <Link to={`/tickets/${done.id}`} className="pill p-ink self-start">View your ticket</Link>
          </div>
          <p className="aside"><Link to="/tickets">Go to My tickets</Link></p>
        </main>
      </Shell>
    );
  }

  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Raise a <span className="ser">ticket</span></h1>
        <p className="art-lead">Tell us what's going on. Please don't include card numbers or passwords.</p>
        <form className="card form" onSubmit={submit} noValidate>
          <label htmlFor="rs">Subject</label>
          <input id="rs" maxLength={120} value={f.subject} onChange={set("subject")} required />
          {hints.length > 0 && (
            <aside className="suggest" aria-label="Suggested guides">
              <p className="suggest-h">These guides might help</p>
              <ul>{hints.map((a) => <li key={a.slug}><Link to={`/help/${a.slug}`}>{a.title}</Link><span>{a.summary}</span></li>)}</ul>
              <p className="hint">Didn't find it? Carry on and send your ticket.</p>
            </aside>
          )}
          <label htmlFor="rt">Category <span className="opt">(optional)</span></label>
          <select id="rt" value={f.topic} onChange={set("topic")}>
            <option value="">Choose a category</option>
            {TOPICS.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <label htmlFor="rd">Describe what's happening</label>
          <textarea id="rd" rows={6} maxLength={4000} value={f.description} onChange={set("description")} required />
          <label htmlFor="ro">Order number <span className="opt">(optional)</span></label>
          <input id="ro" value={f.order} onChange={set("order")} />
          {error && <p role="alert" className="err">{error}</p>}
          <button className="pill p-ink" type="submit" disabled={busy}>{busy ? "Sending…" : "Send ticket"}</button>
        </form>
      </main>
    </Shell>
  );
}
