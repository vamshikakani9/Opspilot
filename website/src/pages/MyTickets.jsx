import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";

/** Formats an ISO time for the customer's own clock. */
export function when(iso) {
  return iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
}

/** The customer's ticket list, newest first, with each ticket's stage. */
export default function MyTickets() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.tickets().then(setRows).catch((e) => setError(e.message));
  }, []);
  return (
    <Shell theme="light">
      <main className="wrap">
        <div className="page-head">
          <h1 className="h-page">My <span className="ser">tickets</span></h1>
          <Link to="/tickets/new" className="pill p-ink">Raise a ticket</Link>
        </div>
        {error && <p role="alert" className="err">{error}</p>}
        {rows === null && !error && <p role="status">Loading…</p>}
        {rows && rows.length === 0 && <p className="art-lead">You haven't raised a ticket yet. <Link to="/tickets/new">Raise your first one.</Link></p>}
        {rows && rows.length > 0 && (
          <ul className="tickets">
            {rows.map((t) => (
              <li key={t.id}>
                <Link to={`/tickets/${t.id}`} className="t-card">
                  <span className="t-no">#{t.id}</span>
                  <span className="t-main"><strong>{t.subject}</strong><span>{t.team} · {when(t.updated_at)}</span></span>
                  <span className={`t-status s${t.stage}`}>{t.status}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>
    </Shell>
  );
}
