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

/** The ops lead's Settings page: the AI auto-reply and auto-draft switches. Changes are audited by the server. */
export default function Settings() {
  const { data: s, error, reload } = useLoad(() => api.autoReplySettings(), [], 15000);
  const { data: d, reload: reloadDraft } = useLoad(() => api.autoDraftSettings(), [], 15000);
  const { data: f, reload: reloadFollow } = useLoad(() => api.reopenFollowupSettings(), [], 15000);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");

  // Runs one switch change and reports the result in words; `then` reloads the setting that changed.
  const change = async (call, message, then) => {
    setBusy(true);
    setProblem("");
    setNote("");
    try { await call(); setNote(message); await then(); } catch (e) { setProblem(e.message); }
    setBusy(false);
  };

  // Flips auto-reply; turning it off cancels replies that are waiting to be sent, so the lead is asked first when there are any.
  const toggle = async () => {
    const turningOff = s.enabled;
    if (turningOff && s.today.held_now > 0 && !window.confirm(`${s.today.held_now} AI repl${s.today.held_now === 1 ? "y is" : "ies are"} waiting to be sent. Turning auto-reply off cancels them. Continue?`)) return;
    await change(() => api.setAutoReply(!s.enabled), turningOff ? "Auto-reply is off. Waiting replies were cancelled." : "Auto-reply is on.", reload);
  };

  // Flips auto-draft; drafts that already exist stay.
  const toggleDraft = () => change(() => api.setAutoDraft(!d.enabled), d.enabled ? "Auto-draft is off." : "Auto-draft is on.", reloadDraft);

  // Flips the AI follow-up after a reopen; replies already held or sent stay.
  const toggleFollow = () => change(() => api.setReopenFollowup(!f.enabled), f.enabled ? "AI follow-up after a reopen is off." : "AI follow-up after a reopen is on.", reloadFollow);

  return (
    <main>
      <PageHeader title="Settings" subtitle="Switches only the ops lead can change. Every change is written to the audit log." />
      {error && !s && <p className="error" role="alert">{error}</p>}
      {!s && !error && <p className="meta" role="status">Loading…</p>}
      {s && (
        <SettingSwitch id="auto-reply" title="AI auto-reply" on={s.enabled} busy={busy} onToggle={toggle}
          facts={[`Needs ${Math.round(s.threshold * 100)}% confidence that it is a plain question`, (s.hold_minutes === 0 ? "Sent straight away" : `Held ${s.hold_minutes} min before sending`),
            `At most ${s.per_customer_limit} per customer per day`, `Today: ${s.today.eligible} ready, ${s.today.held} held, ${s.today.sent} sent`]}>
          When on, a simple question from a customer (nothing about money, accounts or complaints) is answered by the AI from the help documents.
          The reply waits a few minutes so the assignee or you can cancel or edit it, then it is sent automatically. When off, a person writes every reply.
        </SettingSwitch>
      )}
      {d && (
        <SettingSwitch id="auto-draft" title="Auto-draft replies" on={d.enabled} busy={busy} onToggle={toggleDraft}
          facts={["Only for tickets a person must answer", "Never sent: the assignee or you approve it", "Skipped when the daily AI cost limit is reached"]}>
          When on, the AI writes a draft reply for every new ticket that needs a person, so it is ready when the assignee opens it.
          Nothing is sent until the assignee or you press Approve. When off, drafts are made only with the Draft reply button.
        </SettingSwitch>
      )}
      {f && (
        <SettingSwitch id="reopen-followup" title="AI follow-up after a reopen" on={f.enabled} busy={busy} onToggle={toggleFollow}
          facts={["Only the first reopen of a ticket", "Only a new plain question, through every auto-reply check", "At most one follow-up per ticket"]}>
          When on, a customer who says "No, I still need help" and asks a new plain question can get one more AI reply, held and sent like any auto-reply.
          When off, or for a second reopen or any failed check, a person takes over with a draft that never sends itself.
        </SettingSwitch>
      )}
      {problem && <p className="error" role="alert">{problem}</p>}
      {note && <p className="meta" role="status">{note}</p>}
    </main>
  );
}
