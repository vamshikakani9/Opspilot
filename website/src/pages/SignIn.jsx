import { useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import Shell from "../Shell.jsx";

/** Returns the address to go to after signing in: the `next` value if it is a path on this site, else the ticket list. */
export function safeNext(next) {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/tickets";
}

/** The sign-in form; after success it returns the customer to where they were going (for example the ticket form). */
export default function SignIn() {
  const { user, signIn } = useAuth();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const go = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to={next} replace />;

  /** Sends the credentials and shows the API's message on failure. */
  async function submit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await signIn(username.trim(), password);
      go(next, { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Sign <span className="ser">in</span></h1>
        <p className="art-lead">Sign in to raise a ticket and follow your tickets.</p>
        <form className="card form" onSubmit={submit} noValidate>
          <label htmlFor="su">Username</label>
          <input id="su" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
          <label htmlFor="sp">Password</label>
          <input id="sp" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          {error && <p role="alert" className="err">{error}</p>}
          <button className="pill p-ink" type="submit" disabled={busy || !username || !password}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
        <p className="aside"><Link to="/forgot-password">Forgot password?</Link></p>
        <p className="aside">New to Lumo? <Link to={`/signup?next=${encodeURIComponent(next)}`}>Create an account</Link></p>
      </main>
    </Shell>
  );
}
