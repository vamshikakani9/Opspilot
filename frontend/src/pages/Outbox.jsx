import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad, fmt } from "../hooks.js";

/** One recorded message: subject, status, recipient, transport, time and body. */
function Message({ m }) {
  return (
    <div className="card">
      <div className="row"><strong>{m.subject}</strong>
        <span className={`pill ${m.status === "delivered" ? "sent" : "rejected"}`}>{m.status}</span></div>
      <div className="meta">To {m.to_email} · {m.transport} · {fmt(m.created_at)}</div>
      <pre>{m.body}</pre>
      {m.error && <p className="error">{m.error}</p>}
    </div>
  );
}

/** The notices sent to customers that are not replies (password reset emails). Only the ops lead sees this part. */
function Notices() {
  const { data, error } = useLoad(() => api.outboxNotices(), [], 10000);
  return (
    <section aria-labelledby="notices-h">
      <h2 id="notices-h">Customer notices</h2>
      <p className="meta">Emails the system sent on a customer's own request, such as password reset links. In development the link is readable here; elsewhere it is hidden.</p>
      {error && <p className="error">{error}</p>}
      {data && data.length === 0 && <p className="meta">No notices sent yet.</p>}
      {(data || []).map((m) => <Message key={m.id} m={m} />)}
    </section>
  );
}

/** The Outbox: approved replies for every ops user, and customer notices for the ops lead. */
export default function Outbox({ isLead = false }) {
  const { data, error, loading } = useLoad(() => api.outbox(), [], 10000);
  return (
    <main>
      <PageHeader title="Outbox" subtitle={<>Approved replies. With the default <code>mock</code> transport nothing leaves this machine.</>} />
      {error && <p className="error">{error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      {data && data.length === 0 && <p className="meta">No messages sent yet. Approve a draft to see it here.</p>}
      {(data || []).map((m) => <Message key={m.id} m={m} />)}
      {isLead && <Notices />}
    </main>
  );
}
