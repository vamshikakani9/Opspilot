import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";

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
      const { answer } = await api.ask(question);
      setLog((l) => [...l, { question, answer }]);
    } catch (err) {
      setLog((l) => [...l, { question, answer: `Error: ${err.message}`, failed: true }]);
    }
    setBusy(false);
  };
  return (
    <main>
      <PageHeader title="Analytics" subtitle="Ask about your support data in plain English. Claude queries the database through a read-only MCP server." />
      {log.map((m, i) => (
        <div key={i} className="card"><p className="q">{m.question}</p><p className={m.failed ? "a error" : "a"}>{m.answer}</p></div>
      ))}
      <form onSubmit={submit} className="ask">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Which category has the most urgent tickets?" />
        <button disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
    </main>
  );
}
