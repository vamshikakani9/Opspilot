import { useEffect, useState } from "react";
import { api, setUnauthorizedHandler } from "./api.js";
import { useLoad, useStoredState } from "./hooks.js";
import Tickets from "./pages/Tickets.jsx";
import Documents from "./pages/Documents.jsx";
import Outbox from "./pages/Outbox.jsx";
import Audit from "./pages/Audit.jsx";
import Analytics from "./pages/Analytics.jsx";
import AskDocs from "./pages/AskDocs.jsx";
import Usage from "./pages/Usage.jsx";
import AIHealth from "./pages/AIHealth.jsx";
import Login from "./pages/Login.jsx";
import Settings from "./pages/Settings.jsx";
import Portal from "./pages/Portal.jsx";

export const ROLE_LABEL = { ops_specialist: "Specialist", ops_lead: "Ops lead", customer: "Customer" };
// Pages in the sidebar, grouped as in the design. `lead` pages are hidden from specialists (the server also refuses them).
const NAV = [
  ["Support", [["tickets", "Tickets"], ["outbox", "Outbox"]]],
  ["Knowledge", [["documents", "Documents"], ["askdocs", "Ask Docs"]]],
  ["Insights", [["analytics", "Analytics", "lead"], ["usage", "Usage", "lead"], ["aihealth", "AI Health"]]],
  ["System", [["audit", "Audit log", "lead"], ["settings", "Settings", "lead"]]],
];

/** Shows a warning strip when the database or the Claude key is not ready. */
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

/** One connection line in the sidebar: a dot (green, red or grey while unknown) and a label. */
function Status({ label, ok, unknown }) {
  const state = unknown ? "unknown" : ok ? "ok" : "bad";
  return <div className="status-row"><span className={`dot ${state}`} aria-hidden="true" />{label}</div>;
}

/** The top bar: who is signed in, their role, and Sign out. */
function TopBar({ user, onSignOut }) {
  const initials = user.display_name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  return (
    <header className="topbar">
      <div className="user-chip">
        <span className="avatar" aria-hidden="true">{initials}</span>
        <span><strong>{user.display_name}</strong><span className="role">{ROLE_LABEL[user.role] || user.role}</span></span>
      </div>
      <button onClick={onSignOut}>Sign out</button>
    </header>
  );
}

/** The signed-in app for the support team: sidebar, top bar and the page for the chosen tab. */
function Shell({ user, onSignOut }) {
  const isLead = user.role === "ops_lead";
  const [tab, setTab] = useStoredState("opspilot.tab", "tickets");
  const [openTicket, setOpenTicket] = useState(null);   // a ticket another page asked the Tickets page to open
  const health = useLoad(() => api.health(), [], 15000);
  const h = health.data;
  const nav = NAV.map(([group, items]) => [group, items.filter(([, , need]) => !need || isLead)]).filter(([, items]) => items.length);
  const allowed = new Set(nav.flatMap(([, items]) => items.map(([k]) => k)));
  const current = allowed.has(tab) ? tab : "tickets";
  const page = {
    tickets: <Tickets user={user} openId={openTicket} onOpened={() => setOpenTicket(null)} />, documents: <Documents canEdit={isLead} />,
    askdocs: <AskDocs go={setTab} canUpload={isLead} onOpenTicket={(id) => { setOpenTicket(id); setTab("tickets"); }} />, outbox: <Outbox isLead={isLead} />,
    audit: <Audit />, analytics: <Analytics />, usage: <Usage />, aihealth: <AIHealth onOpenTicket={(id) => { setOpenTicket(id); setTab("tickets"); }} />, settings: <Settings />,
  }[current];

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand"><span className="logo" aria-hidden="true">✓</span>OpsPilot</div>
        <nav aria-label="Main">
          {nav.map(([group, items]) => (
            <div key={group} className="nav-group">
              <div className="nav-label">{group}</div>
              {items.map(([k, label]) => (
                <button key={k} className={current === k ? "on" : ""} aria-current={current === k ? "page" : undefined}
                  onClick={() => setTab(k)}>{label}</button>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <div className="status-box">
            <Status label={h?.anthropic_key ? "AI connected" : "AI not configured"} ok={h?.anthropic_key} unknown={!h} />
            <Status label={h?.database ? "SQL Server connected" : "SQL Server unavailable"} ok={h?.database} unknown={!h} />
          </div>
        </div>
      </aside>
      <div className="content">
        <TopBar user={user} onSignOut={onSignOut} />
        <StatusBanner health={health} />
        {page}
      </div>
    </div>
  );
}

/** Decides what to show: nothing while the session is checked, the sign-in page, the customer page or the support app. */
export default function App() {
  const [user, setUser] = useState(undefined);   // undefined = still checking, null = signed out
  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    api.me().then(setUser, () => setUser(null));
    return () => setUnauthorizedHandler(() => {});
  }, []);
  // Ends the session on the server, then returns to the sign-in page even if that call fails.
  const signOut = async () => {
    try { await api.logout(); } catch { /* the page still returns to sign-in */ }
    setUser(null);
  };

  if (user === undefined) return <p className="meta boot" role="status">Loading…</p>;
  if (!user) return <Login onSignedIn={setUser} />;
  if (user.role === "customer") return <Portal user={user} onSignOut={signOut} />;
  return <Shell user={user} onSignOut={signOut} />;
}
