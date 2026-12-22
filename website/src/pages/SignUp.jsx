import { useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import Shell from "../Shell.jsx";
import { safeNext } from "./SignIn.jsx";

/** The create-account form; the new account is signed in at once and returned to where they were going. */
export default function SignUp() {
  const { user, signUp } = useAuth();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const go = useNavigate();
  const [f, setF] = useState({ name: "", email: "", username: "", password: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to={next} replace />;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  /** Sends the details and shows the API's message on failure. */
  async function submit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await signUp({ ...f, name: f.name.trim(), email: f.email.trim(), username: f.username.trim() });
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
        <h1 className="h-page">Create an <span className="ser">account</span></h1>
        <p className="art-lead">An account lets you raise tickets and see our replies.</p>
        <form className="card form" onSubmit={submit} noValidate>
          <label htmlFor="n">Your name</label>
          <input id="n" autoComplete="name" value={f.name} onChange={set("name")} required />
          <label htmlFor="e">Email</label>
          <input id="e" type="email" autoComplete="email" value={f.email} onChange={set("email")} required />
          <label htmlFor="u">Username</label>
          <input id="u" autoComplete="username" value={f.username} onChange={set("username")} required aria-describedby="uh" />
          <span id="uh" className="hint">3 to 32 letters, numbers, dots, dashes or underscores.</span>
          <label htmlFor="p">Password</label>
          <input id="p" type="password" autoComplete="new-password" value={f.password} onChange={set("password")} required aria-describedby="ph" />
          <span id="ph" className="hint">At least 8 characters.</span>
          {error && <p role="alert" className="err">{error}</p>}
          <button className="pill p-ink" type="submit" disabled={busy || !f.name || !f.email || !f.username || !f.password}>{busy ? "Creating…" : "Create account"}</button>
        </form>
        <p className="aside">Already have an account? <Link to={`/signin?next=${encodeURIComponent(next)}`}>Sign in</Link></p>
      </main>
    </Shell>
  );
}
