import { useState } from "react";
import { api } from "./api.js";
import { useLoad, useStoredState } from "./hooks.js";
import Tickets from "./pages/Tickets.jsx";
import Documents from "./pages/Documents.jsx";
import Outbox from "./pages/Outbox.jsx";
import Audit from "./pages/Audit.jsx";
import Analytics from "./pages/Analytics.jsx";
import Usage from "./pages/Usage.jsx";

const TABS = [
  ["tickets", "Tickets"], ["documents", "Documents"], ["outbox", "Outbox"],
  ["audit", "Audit"], ["analytics", "Analytics"], ["usage", "Usage"],
];

function StatusBanner() {
  const { data, error } = useLoad(() => api.health(), [], 15000);
  const notes = [];
  if (error) notes.push(error);
  else if (data) {
    if (!data.database) notes.push("The database is unavailable. Is SQL Server running?");
    if (!data.anthropic_key) notes.push("No ANTHROPIC_API_KEY in .env, so triage, drafting and analytics will fail until one is added (a signed-in `ant` profile also works). Everything else works.");
  }
  return notes.length ? <div className="banner">{notes.map((n) => <div key={n}>{n}</div>)}</div> : null;
}

export default function App() {
  const [tab, setTab] = useStoredState("opspilot.tab", "tickets");
  const [reviewer, setReviewer] = useStoredState("opspilot.reviewer", "");
  const [draftName, setDraftName] = useState(reviewer);
  const page = {
    tickets: <Tickets reviewer={reviewer.trim()} />, documents: <Documents />, outbox: <Outbox />,
    audit: <Audit />, analytics: <Analytics />, usage: <Usage />,
  }[tab] || <Tickets reviewer={reviewer.trim()} />;

  return (
    <>
      <header>
        <h1>OpsPilot</h1>
        <nav>
          {TABS.map(([k, label]) => (
            <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>
          ))}
        </nav>
        <label className="reviewer">Reviewer
          <input value={draftName} placeholder="Your name" maxLength={100}
            onChange={(e) => setDraftName(e.target.value)} onBlur={() => setReviewer(draftName)} />
        </label>
      </header>
      <StatusBanner />
      {page}
    </>
  );
}
