import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad } from "../hooks.js";

/** One on/off setting: a title, a plain explanation, the switch, and a line of facts below. */
export function SettingSwitch({ id, title, children, on, busy, onToggle, facts }) {
  return (
    <section className="card set-card" aria-labelledby={`${id}-h`}>
      <div className="set-row">
        <div>
          <h3 id={`${id}-h`}>{title}</h3>
          <p className="meta">{children}</p>
        </div>
        <button role="switch" aria-checked={on} aria-labelledby={`${id}-h`} className="set-switch" disabled={busy} onClick={onToggle}>{on ? "On" : "Off"}</button>
      </div>
      {facts && <ul className="set-facts">{facts.map((f) => <li key={f}>{f}</li>)}</ul>}
    </section>
  );
}

/** The ops lead's Settings page: the AI auto-reply switch with its limits and today's counts. Changes are audited by the server. */
export default function Settings() {
  const { data: s, error, reload } = useLoad(() => api.autoReplySettings(), [], 15000);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");

  // Flips the switch; turning it off cancels replies that are waiting to be sent, so the lead is asked first when there are any.
  const toggle = async () => {
    const turningOff = s.enabled;
    if (turningOff && s.today.held_now > 0 && !window.confirm(`${s.today.held_now} AI repl${s.today.held_now === 1 ? "y is" : "ies are"} waiting to be sent. Turning auto-reply off cancels them. Continue?`)) return;
    setBusy(true);
    setProblem("");
    setNote("");
    try {
      await api.setAutoReply(!s.enabled);
      setNote(turningOff ? "Auto-reply is off. Waiting replies were cancelled." : "Auto-reply is on.");
      await reload();
    } catch (e) { setProblem(e.message); }
    setBusy(false);
  };

  return (
    <main>
      <PageHeader title="Settings" subtitle="Switches only the ops lead can change. Every change is written to the audit log." />
      {error && !s && <p className="error" role="alert">{error}</p>}
      {!s && !error && <p className="meta" role="status">Loading…</p>}
      {s && (
        <SettingSwitch id="auto-reply" title="AI auto-reply" on={s.enabled} busy={busy} onToggle={toggle}
          facts={[`Needs ${Math.round(s.threshold * 100)}% confidence that it is a plain question`, `Held ${s.hold_minutes} min before sending`,
            `At most ${s.per_customer_limit} per customer per day`, `Today: ${s.today.eligible} ready, ${s.today.held} held, ${s.today.sent} sent`]}>
          When on, a simple question from a customer (nothing about money, accounts or complaints) is answered by the AI from the help documents.
          The reply waits a few minutes so the assignee or you can cancel or edit it, then it is sent automatically. When off, a person writes every reply.
        </SettingSwitch>
      )}
      {problem && <p className="error" role="alert">{problem}</p>}
      {note && <p className="meta" role="status">{note}</p>}
    </main>
  );
}
