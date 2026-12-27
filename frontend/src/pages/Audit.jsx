import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad, fmt } from "../hooks.js";

export default function Audit() {
  const [action, setAction] = useState("");
  const { data, error, loading } = useLoad(() => api.audit({ action, limit: 200 }), [action], 10000);
  return (
    <main>
      <PageHeader title="Audit log" subtitle="Every ticket analysis, draft, tool call, approval and document change. Refreshes every 10 seconds." />
      <input placeholder="Filter by action (e.g. reply_, tool:, triage)" value={action} onChange={(e) => setAction(e.target.value)} />
      {error && <p className="error">{error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      <table>
        <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Detail</th></tr></thead>
        <tbody>
          {(data || []).map((r) => (
            <tr key={r.id}><td>{fmt(r.created_at)}</td><td>{r.actor}</td><td>{r.action}</td><td className="detail">{r.detail}</td></tr>
          ))}
        </tbody>
      </table>
      {data && data.length === 0 && <p className="meta">Nothing logged yet.</p>}
    </main>
  );
}
