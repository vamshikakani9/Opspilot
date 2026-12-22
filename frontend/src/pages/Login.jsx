import { useState } from "react";
import { api } from "../api.js";

/** Returns "Good morning", "Good afternoon" or "Good evening" for the given hour (0-23). */
export function greeting(hour = new Date().getHours()) {
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

const STEPS = [
  ["A ticket arrives", "The AI analyses its category, priority and tone."],
  ["A reply is drafted", "Using only your documents, with sources shown."],
  ["You approve it", "A person approves every reply, except simple questions answered from the help guides."],
];
const PROMISES = [["PII masked", "before text leaves"], ["Read-only data", "for AI queries"], ["Fully audited", "every action logged"]];

/** The sign-in page: brand panel on the left, username and password form on the right. Calls onSignedIn with the user. */
export default function Login({ onSignedIn }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [keep, setKeep] = useState(false);
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [caps, setCaps] = useState(false);

  // Signs in; the server gives the same message for a wrong username and a wrong password.
  const submit = async (e) => {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError("Enter your username and password.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api.login(username.trim(), password, keep));
    } catch (x) {
      setError(x.message);
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <aside className="login-brand">
        <span className="orb orb-a" aria-hidden="true" />
        <span className="orb orb-b" aria-hidden="true" />
        <div className="login-logo">
          <svg width="44" height="44" viewBox="0 0 44 44" aria-hidden="true">
            <rect width="44" height="44" rx="12" fill="#5B3DF5" />
            <circle cx="20" cy="22" r="9" fill="none" stroke="#fff" strokeWidth="3.2" />
            <path d="M27 15l7-5M30 10h4v4" stroke="#C4B8FF" strokeWidth="2.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <div><div className="login-name">OpsPilot</div><div className="login-tag">AI Support Operations</div></div>
        </div>
        <div className="login-pitch">
          <h1>AI drafts.<br /><span>You decide.</span></h1>
          <p>Support tickets are analysed in seconds and answered from your own documents. A person approves every reply, except simple questions answered from our help guides.</p>
        </div>
        <ol className="login-steps" aria-label="How OpsPilot works">
          {STEPS.map(([title, text], i) => (
            <li key={title}>
              <span className="step-col"><span className={`step-dot ${i === STEPS.length - 1 ? "last" : ""}`}>{i + 1}</span>{i < STEPS.length - 1 && <span className="step-line" />}</span>
              <span className="step-text"><strong>{title}</strong><span>{text}</span></span>
            </li>
          ))}
        </ol>
        <div className="login-promises">
          {PROMISES.map(([title, text]) => <div key={title}><strong>{title}</strong><span>{text}</span></div>)}
        </div>
        <div className="login-foot">Runs on your own machine. Your data stays local.</div>
      </aside>

      <main className="login-main">
        <div className="login-card-wrap">
          <div>
            <p className="login-greeting">{greeting()}</p>
            <h2>Sign in to OpsPilot</h2>
          </div>
          <form className="login-form" onSubmit={submit} noValidate>
            {error && <div className="login-error" role="alert">{error}</div>}
            <div className="field">
              <label htmlFor="login-username">Username</label>
              <input id="login-username" autoComplete="username" autoCapitalize="none" spellCheck={false} maxLength={64}
                placeholder="Your username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus />
            </div>
            <div className="field">
              <label htmlFor="login-password">Password</label>
              <div className="pw-wrap">
                <input id="login-password" type={shown ? "text" : "password"} autoComplete="current-password" maxLength={128}
                  placeholder="Enter your password" value={password} aria-describedby="login-caps"
                  onChange={(e) => setPassword(e.target.value)}
                  onKeyUp={(e) => setCaps(e.getModifierState?.("CapsLock") ?? false)} />
                <button type="button" className="pw-toggle" aria-pressed={shown} aria-label={shown ? "Hide password" : "Show password"}
                  onClick={() => setShown(!shown)}>{shown ? "Hide" : "Show"}</button>
              </div>
              <span id="login-caps" className="caps" aria-live="polite">{caps ? "Caps Lock is on." : ""}</span>
            </div>
            <label className="keep"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />Keep me signed in on this computer</label>
            <button type="submit" className="login-submit" disabled={busy}>
              {busy && <span className="spinner" aria-hidden="true" />}
              <span role="status">{busy ? "Signing in…" : "Sign in"}</span>
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
