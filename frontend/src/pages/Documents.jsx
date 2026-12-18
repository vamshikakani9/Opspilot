import { useState } from "react";
import { api } from "../api.js";
import { useLoad, fmt } from "../hooks.js";

export default function Documents() {
  const { data, error, loading, reload } = useLoad(() => api.documents(), []);
  const [f, setF] = useState({ title: "", content: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const add = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try { await api.createDocument(f); setF({ title: "", content: "" }); await reload(); } catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const remove = async (d) => {
    if (!window.confirm(`Delete "${d.title}"? The agent will stop using it.`)) return;
    try { await api.deleteDocument(d.id); await reload(); } catch (x) { setErr(x.message); }
  };

  return (
    <main>
      <h2>Knowledge base</h2>
      <p className="meta">The agent answers tickets only from these documents.</p>
      <form className="card" onSubmit={add}>
        <strong>Add document</strong>
        <input placeholder="Title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required maxLength={300} />
        <textarea rows={5} placeholder="Content" value={f.content} onChange={(e) => setF({ ...f, content: e.target.value })} required />
        <div className="actions"><button className="ok" disabled={busy}>{busy ? "Adding…" : "Add"}</button></div>
      </form>
      {(err || error) && <p className="error">{err || error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      {(data || []).map((d) => (
        <div key={d.id} className="card">
          <div className="row"><strong>{d.title}</strong>
            <button className="danger" onClick={() => remove(d)}>Delete</button></div>
          <p className="body">{d.content}</p>
          <span className="meta">Added {fmt(d.created_at)}</span>
        </div>
      ))}
    </main>
  );
}
