import { useState } from "react";
import { api } from "../api.js";
import { useLoad, fmt } from "../hooks.js";

const STATUSES = ["new", "triaged", "drafted", "resolved"];
const EMPTY = { customer_email: "", subject: "", body: "" };

function NewTicket({ onCreated, onCancel }) {
  const [f, setF] = useState(EMPTY);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const t = await api.createTicket(f);
      setF(EMPTY);
      onCreated(t.id);
    } catch (x) {
      setErr(x.message);
    }
    setBusy(false);
  };
  return (
    <form className="card" onSubmit={submit}>
      <strong>New ticket</strong>
      <input type="email" placeholder="Customer email" value={f.customer_email} onChange={set("customer_email")} required />
      <input placeholder="Subject" value={f.subject} onChange={set("subject")} required maxLength={300} />
      <textarea rows={5} placeholder="Describe the issue" value={f.body} onChange={set("body")} required />
      {err && <p className="error">{err}</p>}
      <div className="actions">
        <button className="ok" disabled={busy}>{busy ? "Creating…" : "Create"}</button>
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function Inbox({ selected, onOpen, refreshKey }) {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const { data, error, loading, reload } = useLoad(() => api.tickets({ status, q }), [status, q, refreshKey], 10000);
  return (
    <div>
      <div className="filters">
        <input placeholder="Search tickets" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      <button className="wide" onClick={() => setCreating(!creating)}>{creating ? "Close form" : "+ New ticket"}</button>
      {creating && <NewTicket onCancel={() => setCreating(false)}
        onCreated={(id) => { setCreating(false); reload(); onOpen(id); }} />}
      {error && <p className="error">{error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      {data && data.length === 0 && <p className="meta">No tickets match.</p>}
      <ul className="inbox">
        {(data || []).map((t) => (
          <li key={t.id} className={t.id === selected ? "active" : ""} onClick={() => onOpen(t.id)}>
            <strong>{t.subject}</strong>
            <div className="meta">{t.customer_email} · {fmt(t.created_at)}</div>
            <div>
              <span className={`pill ${t.status}`}>{t.status}</span>
              {t.priority && <span className={`pill p-${t.priority}`}>{t.priority}</span>}
              {t.category && <span className="pill">{t.category}</span>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TicketDetail({ id, reviewer, onChange }) {
  const { data: t, error: loadError, reload } = useLoad(() => api.ticket(id), [id], 10000);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [edit, setEdit] = useState({});

  const run = async (label, fn) => {
    setBusy(label);
    setError("");
    try { await fn(); await reload(); onChange(); } catch (e) { setError(e.message); }
    setBusy("");
  };
  if (loadError) return <p className="error">{loadError}</p>;
  if (!t) return <p className="meta">Loading…</p>;
  return (
    <div>
      <h2>{t.subject}</h2>
      <p className="meta">{t.customer_email} · {fmt(t.created_at)}</p>
      <p className="body">{t.body}</p>
      <div className="actions">
        <button disabled={!!busy} onClick={() => run("triage", () => api.triage(id))}>
          {busy === "triage" ? "Triaging…" : "Triage"}
        </button>
        <button disabled={!!busy} onClick={() => run("draft", () => api.draft(id))}>
          {busy === "draft" ? "Drafting…" : "Draft reply"}
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      <h3>Replies</h3>
      {t.replies.length === 0 && <p className="meta">No drafts yet.</p>}
      {t.replies.map((r) => (
        <div key={r.id} className="card">
          <span className={`pill ${r.status}`}>{r.status}</span>
          {r.reviewer && <span className="meta"> by {r.reviewer}</span>}
          {r.status === "pending" ? (
            <>
              <textarea rows={8} value={edit[r.id] ?? r.draft}
                onChange={(e) => setEdit({ ...edit, [r.id]: e.target.value })} />
              {!reviewer && <p className="meta">Enter your reviewer name (top right) to approve or reject.</p>}
              <div className="actions">
                <button className="ok" disabled={!!busy || !reviewer}
                  onClick={() => run("approve", () => api.approve(r.id, reviewer, edit[r.id] ?? null))}>
                  Approve &amp; send</button>
                <button className="danger" disabled={!!busy || !reviewer}
                  onClick={() => run("reject", () => api.reject(r.id, reviewer))}>Reject</button>
              </div>
            </>
          ) : <pre>{r.draft}</pre>}
        </div>
      ))}
    </div>
  );
}

export default function Tickets({ reviewer }) {
  const [sel, setSel] = useState(null);
  const [tick, setTick] = useState(0);
  return (
    <main className="split">
      <Inbox selected={sel} onOpen={setSel} refreshKey={tick} />
      <section>
        {sel ? <TicketDetail key={sel} id={sel} reviewer={reviewer} onChange={() => setTick((n) => n + 1)} />
          : <p className="meta">Select a ticket, or create one.</p>}
      </section>
    </main>
  );
}
