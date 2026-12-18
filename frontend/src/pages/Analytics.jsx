import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";

/** The SQL Claude ran for an answer, so a manager can check where the numbers came from. Hidden until asked for. */
function GeneratedSql({ queries }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="sql">
      <button className="sql-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide generated SQL" : "Show generated SQL"}
      </button>
      {open && queries.map((q, i) => (
        <pre key={i} className="code">{`-- read-only query${queries.length > 1 ? ` ${i + 1}` : ""}${q.ok ? "" : " (rejected or failed)"}\n${q.sql}`}</pre>
      ))}
    </div>
  );
}

export default function Analytics() {
  const [q, setQ] = useState("");
  const [log, setLog] = useState([]);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    if (!q.trim()) return;
    const question = q;
    setQ("");
    setBusy(true);
    try {
      const { answer, queries } = await api.ask(question);
      setLog((l) => [...l, { question, answer, queries: queries || [] }]);
    } catch (err) {
      setLog((l) => [...l, { question, answer: `Error: ${err.message}`, failed: true }]);
    }
    setBusy(false);
  };
  return (
    <main>
      <PageHeader title="Analytics" subtitle="Ask about your support data in plain English. Claude queries the database through a read-only MCP server." />
      {log.map((m, i) => (
        <div key={i} className="card">
          <p className="q">{m.question}</p>
          <p className={m.failed ? "a error" : "a"}>{m.answer}</p>
          {m.queries?.length > 0 && <GeneratedSql queries={m.queries} />}
        </div>
      ))}
      <form onSubmit={submit} className="ask">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Which category has the most urgent tickets?" />
        <button disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
    </main>
  );
}
