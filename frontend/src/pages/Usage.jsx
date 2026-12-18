import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad } from "../hooks.js";

export default function Usage() {
  const [days, setDays] = useState(30);
  const { data: s, error, loading } = useLoad(() => api.usage(days), [days], 30000);
  if (error) return <main><p className="error">{error}</p></main>;
  if (loading && !s) return <main><p className="meta">Loading…</p></main>;
  const t = s.totals;
  const stats = [
    ["Requests", t.requests], ["Total tokens", t.total_tokens.toLocaleString()],
    ["Cost", `$${t.cost_usd.toFixed(4)}`], ["Avg latency", `${Math.round(t.avg_latency_ms)} ms`], ["Errors", t.errors],
  ];
  return (
    <main>
      <PageHeader title="API usage" subtitle="Claude tokens, cost and latency, recorded for every call.">
        <select value={days} onChange={(e) => setDays(+e.target.value)} aria-label="Period">
          {[1, 7, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </PageHeader>
      <div className="stats">
        {stats.map(([k, v]) => <div key={k} className="stat"><div className="meta">{k}</div><strong>{v}</strong></div>)}
      </div>
      <h3>By feature</h3>
      <table><thead><tr><th>Feature</th><th>Requests</th><th>Tokens</th><th>Cost</th><th>Avg ms</th><th>Errors</th></tr></thead>
        <tbody>{s.by_feature.map((r) => (
          <tr key={r.feature}><td>{r.feature}</td><td>{r.requests}</td><td>{r.total_tokens.toLocaleString()}</td>
            <td>${r.cost_usd.toFixed(4)}</td><td>{r.avg_latency_ms}</td><td>{r.errors}</td></tr>))}</tbody></table>
      <h3>Daily</h3>
      <table><thead><tr><th>Day</th><th>Requests</th><th>Tokens</th><th>Cost</th></tr></thead>
        <tbody>{s.daily.map((r) => (
          <tr key={r.day}><td>{r.day}</td><td>{r.requests}</td><td>{r.total_tokens.toLocaleString()}</td><td>${r.cost_usd.toFixed(4)}</td></tr>))}</tbody></table>
      {s.recent_errors.length > 0 && (<><h3>Recent errors</h3>
        <ul>{s.recent_errors.map((e, i) => <li key={i} className="error">{e.created_at} · {e.feature}: {e.error}</li>)}</ul></>)}
    </main>
  );
}
