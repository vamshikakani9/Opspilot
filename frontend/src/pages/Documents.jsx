import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad, fmt } from "../hooks.js";

/** The knowledge base. Only the ops lead (canEdit) can add, upload or delete; specialists read. */
export default function Documents({ canEdit = true }) {
  const { data, error, loading, reload } = useLoad(() => api.documents(), []);
  const [f, setF] = useState({ title: "", content: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  // The agent reads every document, so warn when a new one contains text that looks like instructions to the AI.
  const flagged = (doc) => setNotice(doc?.security_flags?.length
    ? `⚠ "${doc.title}" was saved, but it ${doc.security_flags.join("; it ")}. Check the text: the AI reads every document.` : "");

  const add = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try { flagged(await api.createDocument(f)); setF({ title: "", content: "" }); await reload(); } catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const [file, setFile] = useState(null);
  const [upTitle, setUpTitle] = useState("");
  const [fileKey, setFileKey] = useState(0);
  const upload = async (e) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      flagged(await api.uploadDocument(file, upTitle));
      setFile(null); setUpTitle(""); setFileKey((k) => k + 1);
      await reload();
    } catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const remove = async (d) => {
    if (!window.confirm(`Delete "${d.title}"? The agent will stop using it.`)) return;
    try { await api.deleteDocument(d.id); await reload(); } catch (x) { setErr(x.message); }
  };

  return (
    <main>
      <PageHeader title="Knowledge base" subtitle="The agent answers tickets only from these documents." />
      {canEdit && <form className="card" onSubmit={add}>
        <strong>Add document</strong>
        <input placeholder="Title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required maxLength={300} />
        <textarea rows={5} placeholder="Content" value={f.content} onChange={(e) => setF({ ...f, content: e.target.value })} required />
        <div className="actions"><button className="ok" disabled={busy}>{busy ? "Adding…" : "Add"}</button></div>
      </form>}
      {canEdit && <form className="card" onSubmit={upload}>
        <strong>Upload a file</strong>
        <p className="meta">Text files (.txt, .md, .csv, .json, .log), Word documents (.docx) or PDFs with selectable text. Up to 5 MB.</p>
        <input key={fileKey} type="file" aria-label="File" accept=".txt,.md,.markdown,.csv,.log,.json,.pdf,.docx"
               onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <input placeholder="Title (optional, defaults to the file name)" value={upTitle}
               onChange={(e) => setUpTitle(e.target.value)} maxLength={300} />
        <div className="actions"><button className="ok" disabled={busy || !file}>{busy ? "Uploading…" : "Upload"}</button></div>
      </form>}
      {notice && <p className="warning" role="alert">{notice}</p>}
      {(err || error) && <p className="error">{err || error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      {(data || []).map((d) => (
        <div key={d.id} className="card">
          <div className="row"><strong>{d.title}</strong>
            {canEdit && <button className="danger" onClick={() => remove(d)}>Delete</button>}</div>
          <p className="body">{d.content}</p>
          <span className="meta">Added {fmt(d.created_at)}</span>
        </div>
      ))}
    </main>
  );
}
