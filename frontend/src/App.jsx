import { useState } from "react";
import { api } from "./api.js";
import { useLoad, useStoredState } from "./hooks.js";
import Tickets from "./pages/Tickets.jsx";
import Documents from "./pages/Documents.jsx";
import Outbox from "./pages/Outbox.jsx";
import Audit from "./pages/Audit.jsx";
import Analytics from "./pages/Analytics.jsx";
import AskDocs from "./pages/AskDocs.jsx";
import Usage from "./pages/Usage.jsx";

const NAV = [
  [null, [["tickets", "Tickets"], ["documents", "Documents"], ["askdocs", "Ask Docs"], ["analytics", "Analytics"]]],
  ["System", [["outbox", "Outbox"], ["audit", "Audit"], ["usage", "Usage"]]],
];

function StatusBanner({ health }) {
  const { data, error } = health;
  const notes = [];
  if (error) notes.push(error);
  else if (data) {
    if (!data.database) notes.push("The database is unavailable. Is SQL Server running?");
    if (!data.anthropic_key) notes.push("No ANTHROPIC_API_KEY in .env, so ticket analysis, drafting and analytics will fail until one is added (a signed-in `ant` profile also works). Everything else works.");
  }
  return notes.length ? <div className="banner" role="status">{notes.map((n) => <div key={n}>{n}</div>)}</div> : null;
}

function Status({ label, ok, unknown }) {
  const state = unknown ? "unknown" : ok ? "ok" : "bad";
  return <div className="status-row"><span className={`dot ${state}`} aria-hidden="true" />{label}</div>;
}

export default function App() {
  const [tab, setTab] = useStoredState("opspilot.tab", "tickets");
  const [reviewer, setReviewer] = useStoredState("opspilot.reviewer", "");
  const [draftName, setDraftName] = useState(reviewer);
  const [openTicket, setOpenTicket] = useState(null);   // a ticket another page asked the Tickets page to open
  const health = useLoad(() => api.health(), [], 15000);
  const h = health.data;
  const page = {
    tickets: <Tickets reviewer={reviewer.trim()} openId={openTicket} onOpened={() => setOpenTicket(null)} />, documents: <Documents />,
    askdocs: <AskDocs go={setTab} reviewer={reviewer.trim()} onOpenTicket={(id) => { setOpenTicket(id); setTab("tickets"); }} />, outbox: <Outbox />,
    audit: <Audit />, analytics: <Analytics />, usage: <Usage />,
  }[tab] || <Tickets reviewer={reviewer.trim()} />;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand"><span className="logo" aria-hidden="true">✓</span>OpsPilot</div>
        <nav aria-label="Main">
          {NAV.map(([group, items]) => (
            <div key={group || "main"} className="nav-group">
              {group && <div className="nav-label">{group}</div>}
              {items.map(([k, label]) => (
                <button key={k} className={tab === k ? "on" : ""} aria-current={tab === k ? "page" : undefined}
                  onClick={() => setTab(k)}>{label}</button>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <label className="reviewer">Reviewer
            <input value={draftName} placeholder="Your name" maxLength={100}
              onChange={(e) => setDraftName(e.target.value)} onBlur={() => setReviewer(draftName)} />
          </label>
          <div className="status-box">
            <Status label={h?.anthropic_key ? "Claude API connected" : "Claude API not configured"} ok={h?.anthropic_key} unknown={!h} />
            <Status label={h?.database ? "SQL Server connected" : "SQL Server unavailable"} ok={h?.database} unknown={!h} />
          </div>
        </div>
      </aside>
      <div className="content">
        <StatusBanner health={health} />
        {page}
      </div>
    </div>
  );
}
