import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";

const MIN = 8;

/** The page the reset email links to: choose a new password. The link works once; afterwards the customer signs in again. */
export default function ResetPassword() {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  /** Checks the two passwords match, then sends the new one with the token and shows the result. */
  async function submit(e) {
    e.preventDefault();
    setError("");
    if (password.length < MIN) return setError(`Choose a password of at least ${MIN} characters.`);
    if (password !== again) return setError("The two passwords are not the same.");
    setBusy(true);
    try {
      await api.resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Choose a new <span className="ser">password</span></h1>
        {done ? (
          <section className="card form" aria-live="polite">
            <p role="status">Your password has been changed. For your safety you have been signed out everywhere.</p>
            <Link className="pill p-ink" to="/signin">Sign in</Link>
          </section>
        ) : !token ? (
          <p className="art-lead">This link is missing its code. <Link to="/forgot-password">Ask for a new link</Link>.</p>
        ) : (
          <form className="card form" onSubmit={submit} noValidate>
            <label htmlFor="np">New password</label>
            <input id="np" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            <label htmlFor="np2">Type it again</label>
            <input id="np2" type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} required />
            {error && <p role="alert" className="err">{error}</p>}
            {error && /not valid|expired/.test(error) && <p className="aside"><Link to="/forgot-password">Ask for a new link</Link></p>}
            <button className="pill p-ink" type="submit" disabled={busy || !password || !again}>{busy ? "Saving…" : "Change password"}</button>
          </form>
        )}
      </main>
    </Shell>
  );
}
