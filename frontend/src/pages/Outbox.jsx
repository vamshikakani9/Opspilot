import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad, fmt } from "../hooks.js";

export default function Outbox() {
  const { data, error, loading } = useLoad(() => api.outbox(), [], 10000);
  return (
    <main>
      <PageHeader title="Outbox" subtitle={<>Approved replies. With the default <code>mock</code> transport nothing leaves this machine.</>} />
      {error && <p className="error">{error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      {data && data.length === 0 && <p className="meta">No messages sent yet. Approve a draft to see it here.</p>}
      {(data || []).map((m) => (
        <div key={m.id} className="card">
          <div className="row"><strong>{m.subject}</strong>
            <span className={`pill ${m.status === "delivered" ? "sent" : "rejected"}`}>{m.status}</span></div>
          <div className="meta">To {m.to_email} · {m.transport} · {fmt(m.created_at)}</div>
          <pre>{m.body}</pre>
          {m.error && <p className="error">{m.error}</p>}
        </div>
      ))}
    </main>
  );
}
