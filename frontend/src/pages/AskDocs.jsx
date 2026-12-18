import { useRef, useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad } from "../hooks.js";

/** Renders an answer with each valid [n] citation as a numbered chip; other text, including unknown numbers, stays as written. */
function CitedText({ text, docs }) {
  const known = new Map((docs || []).map((d) => [d.n, d.title]));
  return text.split(/(\[\d+\])/).map((part, i) => {   // each piece is plain text or one [n] marker
    const m = part.match(/^\[(\d+)\]$/);
    const n = m && Number(m[1]);
    return n && known.has(n)
      ? <span key={i} className="cite" role="note" aria-label={`Source ${n}: ${known.get(n)}`} title={known.get(n)}>{n}</span>
      : part;
  });
}

/** Turns an answer into text fit for a customer: the [n] source markers are removed (the sources are kept separately). */
const forCustomer = (answer) => answer.replace(/\s*\[\d+\]/g, "").trim();

/** "Use in a reply": saves an answer as a pending draft on a chosen open ticket. Nothing is sent; the draft still needs approval. */
function UseInReply({ turn, reviewer, onOpenTicket, onClose }) {
  const { data: tickets, error: loadError } = useLoad(() => api.tickets(), []);
  const [tid, setTid] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [added, setAdded] = useState(null);
  const open = (tickets || []).filter((t) => t.status !== "resolved");
  // Saves the cleaned answer, with the ids of the documents it cites, as a draft on the chosen ticket.
  const add = async () => {
    setSaving(true);
    setError("");
    try {
      await api.addReply(Number(tid), reviewer, forCustomer(turn.answer), turn.sources.map((s) => s.id));
      setAdded(Number(tid));
    } catch (e) {
      setError(e.message);
    }
    setSaving(false);
  };
  if (added) {
    return (
      <div className="card use-reply" role="status">
        <p>Added as a draft on ticket #{added}. Nothing is sent until you approve it there.</p>
        <div className="actions"><button className="ok" onClick={() => onOpenTicket(added)}>Open ticket</button><button onClick={onClose}>Close</button></div>
      </div>
    );
  }
  return (
    <div className="card use-reply">
      <label>Add to which ticket?
        <select value={tid} onChange={(e) => setTid(e.target.value)}>
          <option value="">Choose a ticket…</option>
          {open.map((t) => <option key={t.id} value={t.id}>#{t.id} · {t.subject}</option>)}
        </select>
      </label>
      {loadError && <p className="error">{loadError}</p>}
      {tickets && open.length === 0 && <p className="meta">There are no open tickets.</p>}
      <p className="meta">The source numbers are removed, and you can edit the text on the ticket before approving.</p>
      {!reviewer && <p className="meta">Enter your reviewer name (bottom left) to add a draft.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions">
        <button className="ok" disabled={!tid || !reviewer || saving} onClick={add}>{saving ? "Adding…" : "Add to draft"}</button>
        <button disabled={saving} onClick={onClose}>Cancel</button>
      </div>
    </div>
  );
}

/** One question and its answer: streams in, then shows citations, a warning if none were given, or the not-found note. */
function Turn({ t, reviewer, onOpenTicket }) {
  const [copied, setCopied] = useState(false);
  const [using, setUsing] = useState(false);
  // Copies the answer text to the clipboard and briefly shows "Copied"; a blocked clipboard just leaves the label alone.
  const copy = async () => {
    try { await navigator.clipboard.writeText(t.answer); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { setCopied(false); }
  };
  const working = t.status === "searching" || t.status === "streaming";
  return (
    <>
      <div className="dq">{t.question}</div>
      <div className="da card">
        {t.status === "searching" && <p className="meta">Searching the documents…</p>}
        {t.status === "done" && !t.found && <p className="notfound"><span className="pill pending">Not found in the documents</span></p>}
        {t.answer && <p className="answer"><CitedText text={t.answer} docs={t.docs} /></p>}
        {t.warning && <p className="warning" role="alert">⚠ {t.warning}</p>}
        {t.error && <p className="error" role="alert">{t.error}</p>}
        {t.status === "stopped" && <p className="meta">Stopped.</p>}
        {(t.status === "done" || t.status === "stopped") && t.answer && (
          <div className="da-foot">
            <button onClick={copy}>{copied ? "Copied" : "Copy"}</button>
            {t.status === "done" && t.found && <button onClick={() => setUsing(!using)} aria-expanded={using}>Use in a reply</button>}
            {t.seconds != null && <span className="meta">Answered in {t.seconds} s</span>}
          </div>
        )}
        {working && t.answer && <span className="meta">Writing…</span>}
      </div>
      {using && <UseInReply turn={t} reviewer={reviewer} onOpenTicket={onOpenTicket} onClose={() => setUsing(false)} />}
    </>
  );
}

/** Answers questions from the uploaded documents only, streamed, with numbered sources (BR-05, BR-06). */
export default function AskDocs({ go, reviewer = "", onOpenTicket }) {
  const [q, setQ] = useState("");
  const [turns, setTurns] = useState([]);
  const [busy, setBusy] = useState(false);
  const abort = useRef(null);
  const { data: docs } = useLoad(() => api.documents(), []);
  // Updates one turn: `change` is an object of new values or a function of the turn's current values.
  const patch = (id, change) => setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...(typeof change === "function" ? change(t) : change) } : t)));

  // Returns the stream-event handler for one turn: it fills in the documents, the streamed text and the final answer.
  const handle = (id) => (e) => {
    if (e.type === "documents") patch(id, { docs: e.documents });
    else if (e.type === "text") patch(id, (t) => ({ status: "streaming", answer: t.answer + e.text }));
    else if (e.type === "done") patch(id, { status: "done", answer: e.answer, found: e.found, sources: e.sources, warning: e.warning, seconds: e.seconds });
    else if (e.type === "error") patch(id, { status: "error", error: e.detail });
  };

  // Starts a question: adds its turn, streams the answer into it, and turns a stop or a failure into a note on the turn.
  const submit = async (ev) => {
    ev.preventDefault();
    const question = q.trim();
    if (!question || busy) return;
    const id = Date.now() + Math.random();
    setTurns((all) => [...all, { id, question, status: "searching", answer: "", docs: [], sources: [], found: true }]);
    setQ("");
    setBusy(true);
    abort.current = new AbortController();
    try {
      await api.askDocs(question, { onEvent: handle(id), signal: abort.current.signal });
    } catch (e) {
      patch(id, e.name === "AbortError" ? { status: "stopped" } : { status: "error", error: e.message });
    }
    setBusy(false);
  };

  const latest = turns[turns.length - 1];
  const sources = latest?.status === "done" ? latest.sources : [];
  return (
    <main>
      <PageHeader title="Ask Docs" subtitle="Answers come only from your uploaded documents, with sources." />
      <div className="askdocs">
        <div>
          {turns.length === 0 && <p className="empty">Ask a question about your documents. If they do not hold the answer, you will be told so instead of getting a guess.</p>}
          {turns.map((t) => <Turn key={t.id} t={t} reviewer={reviewer} onOpenTicket={onOpenTicket} />)}
          <form onSubmit={submit} className="ask">
            <input aria-label="Question" value={q} maxLength={2000} onChange={(e) => setQ(e.target.value)} placeholder="Ask anything about your docs…" />
            {busy ? <button type="button" onClick={() => abort.current?.abort()}>Stop</button> : <button disabled={!q.trim()}>Ask</button>}
          </form>
        </div>
        <aside>
          <h3 className="side-title">Sources</h3>
          {sources.length > 0 ? sources.map((s) => (
            <div key={s.n} className="card source"><span className="cite">{s.n}</span> <strong>{s.title}</strong></div>
          )) : (
            <p className="meta">{latest?.status === "done" ? "No sources: nothing in the documents answered this." : "Sources appear here once an answer is complete."}</p>
          )}
          <div className="card kb">
            <strong>Knowledge base</strong>
            <p className="meta">{docs ? `${docs.length} document${docs.length === 1 ? "" : "s"}` : "Loading…"}</p>
            <button onClick={() => go?.("documents")}>Upload documents</button>
          </div>
        </aside>
      </div>
    </main>
  );
}
