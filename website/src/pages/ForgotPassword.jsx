import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";

/** The Forgot password form: asks for a username or email and always shows the same answer, so it never says who has an account. */
export default function ForgotPassword() {
  const [who, setWho] = useState("");
  const [done, setDone] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  /** Sends the request and shows the API's sentence (or its error). */
  async function submit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      setDone(await api.forgotPassword(who.trim()));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Forgot your <span className="ser">password?</span></h1>
        <p className="art-lead">Enter your username or the email address on your account. We'll send you a link to choose a new password.</p>
        {done ? (
          <section className="card form" aria-live="polite">
            <p role="status">{done.message}</p>
            {/* Shown only when the site runs in development, where there is no real inbox. */}
            {done.demo_link && <p className="aside">Demo: <a href={done.demo_link}>open the reset link</a></p>}
          </section>
        ) : (
          <form className="card form" onSubmit={submit} noValidate>
            <label htmlFor="fp">Username or email</label>
            <input id="fp" autoComplete="username" value={who} onChange={(e) => setWho(e.target.value)} required />
            {error && <p role="alert" className="err">{error}</p>}
            <button className="pill p-ink" type="submit" disabled={busy || !who.trim()}>{busy ? "Sending…" : "Send reset link"}</button>
          </form>
        )}
        <p className="aside"><Link to="/signin">Back to sign in</Link></p>
      </main>
    </Shell>
  );
}
