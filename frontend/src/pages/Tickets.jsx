import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Badge, LABELS, cap } from "../components.jsx";
import { ago, fmt, useLoad } from "../hooks.js";
import AiReplyCard, { aiAnswered, clock, CustomerActions, useCountdown } from "./AiReplyCard.jsx";
import Conversation from "./Conversation.jsx";
import PhotoAssessments from "./PhotoAssessment.jsx";

const EMPTY = { customer_email: "", subject: "", body: "" };
const isHigh = (t) => t.priority === "high" || t.priority === "urgent";
const FILTERS = [
  ["all", "All", () => true],
  ["high", "High priority", (t) => t.status !== "resolved" && isHigh(t)],
  ["new", "Needs analysis", (t) => t.status === "new"],
  ["drafted", "Draft ready", (t) => t.status === "drafted"],
  ["resolved", "Resolved", (t) => t.status === "resolved"],
  ["ai", "AI replied", aiAnswered],
  ["waiting", "Waiting on customer", (t) => t.status === "waiting_customer"],
];

// Open work for the team: a ticket waiting on the customer is not (it does not count towards anyone's load or Needs a lead).
const isOpen = (t) => t.status !== "resolved" && t.status !== "waiting_customer";
const CATEGORY_LIST = ["billing", "account", "shipping", "technical", "other"];
const SOURCE_WORDS = { claude: "Assigned by AI", fallback: "Assigned by the rules", manual: "Assigned by a person" };

/** Says in words why an open ticket has no assignee: tickets from before auto-assignment have no source at all. */
export function unassignedReason(t) {
  if (!t.assignment_source) return "Created before auto-assignment";
  return t.assignment_reason || "Needs a lead";
}

/** Gives the two-letter initials shown in an avatar. */
function initials(name) {
  return (name || "?").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
}

/** Tells whether a ticket belongs in a tab: my open tickets, everything, or every open ticket nobody owns. */
const TABS = {
  mine: (t, me) => isOpen(t) && t.assigned_to === me.id,
  all: () => true,
  needs: (t) => isOpen(t) && t.assigned_to == null,
};

const AI_WARNING = "Images are sent to the AI as they are, so personal data in a screenshot is not masked. "
  + "PDFs are read as text, with emails, phone numbers and card numbers masked.";
const FILE_TYPES = "image/png,image/jpeg,image/gif,image/webp,application/pdf";

/** Picks screenshots or PDFs and asks whether the AI may read them. Files without the tick are kept for people only. */
function AttachmentPicker({ files, onFiles, allowAi, onAllowAi }) {
  return (
    <div className="attach-pick">
      <label>Attach screenshots or PDFs (optional)
        <input type="file" multiple accept={FILE_TYPES} onChange={(e) => onFiles([...e.target.files])} />
      </label>
      {files.length > 0 && (
        <label className="check">
          <input type="checkbox" checked={allowAi} onChange={(e) => onAllowAi(e.target.checked)} />
          Let the AI read {files.length === 1 ? "this file" : "these files"}
        </label>
      )}
      {files.length > 0 && <p className="meta">{allowAi ? AI_WARNING : "Not shared with the AI: only people can open the file."}</p>}
    </div>
  );
}

function NewTicket({ onCreated, onCancel }) {
  const [f, setF] = useState(EMPTY);
  const { data: accounts } = useLoad(() => api.customers(), []);
  const [account, setAccount] = useState("");   // "" means No portal account: the email below is used
  // The customer who will see this ticket: the chosen account, or the one whose email was typed.
  const owner = account ? (accounts || []).find((c) => String(c.id) === account)
    : (accounts || []).find((c) => c.email.toLowerCase() === f.customer_email.trim().toLowerCase());
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState([]);
  const [allowAi, setAllowAi] = useState(false);
  const [made, setMade] = useState(null);   // a ticket that was created but had a file that could not be attached
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  // Creates the ticket, then attaches the files and only then starts the automatic analysis, so Claude sees the files it may read.
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const fields = account ? { customer_user_id: Number(account), subject: f.subject, body: f.body } : f;
      const t = await api.createTicket(fields, { defer: files.length > 0 });
      const problems = [];
      for (const file of files) {
        try { await api.addAttachment(t.id, file, allowAi); } catch (x) { problems.push(`${file.name}: ${x.message}`); }
      }
      if (files.length > 0) await api.autoTriage(t.id).catch(() => {});
      setF(EMPTY);
      if (problems.length) { setMade(t.id); setErr(`Ticket #${t.id} was created, but ${problems.join("; ")}`); } else onCreated(t.id);
    } catch (x) {
      setErr(x.message);
    }
    setBusy(false);
  };
  return (
    <form className="card" onSubmit={submit}>
      <strong>New ticket</strong>
      <select aria-label="Customer account" value={account} onChange={(e) => setAccount(e.target.value)}>
        <option value="">No portal account (enter an email)</option>
        {(accounts || []).map((c) => <option key={c.id} value={c.id}>{c.display_name} · {c.email}</option>)}
      </select>
      {!account && <input type="email" placeholder="Customer email" value={f.customer_email} onChange={set("customer_email")} required />}
      {owner && <p className="meta" role="status">This ticket and approved replies will be visible to {owner.display_name} in their customer portal.</p>}
      <input placeholder="Subject" value={f.subject} onChange={set("subject")} required maxLength={300} />
      <textarea rows={5} placeholder="Describe the issue" value={f.body} onChange={set("body")} required />
      <AttachmentPicker files={files} onFiles={setFiles} allowAi={allowAi} onAllowAi={setAllowAi} />
      {err && <p className="error">{err}</p>}
      <div className="actions">
        {made ? <button type="button" className="ok" onClick={() => onCreated(made)}>Open ticket #{made}</button>
          : <button className="ok" disabled={busy}>{busy ? "Creating…" : "Create"}</button>}
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

const BACKLOG_CAP = 200;   // the backend analyses at most this many per click

/** Describes a finished batch analysis in one line, including why it stopped early. */
function backlogSummary(job) {
  const parts = [`${job.done} analysed`];
  if (job.failed) parts.push(`${job.failed} failed`);
  if (job.skipped) parts.push(`${job.skipped} already done`);
  return `Batch analysis finished: ${parts.join(", ")}.${job.stopped_reason ? ` Stopped early: ${job.stopped_reason}` : ""}`;
}

/** Offers "Analyse all new tickets" for tickets still new: one Message Batches job with a cost note and progress.
 *  It runs on the server, so progress survives a page refresh; `onActive` lets the list refresh faster meanwhile. */
function BacklogTriage({ pending, onActive }) {
  const [pollMs, setPollMs] = useState(0);
  const { data: job, reload } = useLoad(() => api.backlogStatus(), [], pollMs);
  const [result, setResult] = useState("");
  const [error, setError] = useState("");
  const wasRunning = useRef(false);
  const running = !!job?.running;

  useEffect(() => {
    setPollMs(running ? 2000 : 0);
    onActive(running);
    if (wasRunning.current && !running && job) setResult(backlogSummary(job));   // it just finished while we were watching
    wasRunning.current = running;
  }, [running]); // eslint-disable-line react-hooks/exhaustive-deps

  const click = async () => {
    const n = Math.min(pending, BACKLOG_CAP);
    const more = pending > BACKLOG_CAP ? ` (the first ${BACKLOG_CAP}; run it again for the rest)` : "";
    if (!window.confirm(`Analyse ${n} new ticket${n === 1 ? "" : "s"} with AI${more}?\n\nThey go to the AI as one batch at half price. Results usually arrive within an hour (up to 24 hours) and the tickets stay New until then. You can keep working.`)) return;
    setError("");
    setResult("");
    try { await api.startBacklog(); await reload(); } catch (e) { setError(e.message); }
  };
  const label = running ? `AI is analysing: ${job.processed} of ${job.total} ready…` : `Analyse all new tickets (${pending})`;
  return (
    <>
      <button disabled={running || pending === 0} onClick={click}
        title={pending === 0 ? "Every ticket has already been analysed" : "Analyse every ticket that is still new"}>{label}</button>
      {(result || error) && (
        <p className={error ? "error backlog-note" : "meta backlog-note"} role="status">{error || result}</p>
      )}
    </>
  );
}

const ROLE_WORDS = { ops_lead: "Ops lead", ops_specialist: "Specialist" };
const STATUS_CHIP = { new: "neutral", triaged: "analysed", drafted: "draft", waiting_customer: "waiting", resolved: "low" };

/** Picks the greeting for an hour of the day (0 to 23). */
export function greeting(hour) {
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

/** Says what should happen next on a ticket, from its status and owner; it only describes, the ticket page does the work.
 *  `action` is true when the label is a button that opens the ticket. */
export function nextStep(t, user) {
  const lead = user.role === "ops_lead";
  if (t.status === "resolved") return { label: "Done", action: false };
  if (t.status === "waiting_customer") return { label: "Waiting on customer", action: false };
  if (t.assigned_to == null) return lead ? { label: "Assign", action: true } : { label: "Waiting for the ops lead", action: false };
  if (t.status === "new") return { label: "Analyse with AI", action: true };
  if (t.status === "triaged") return { label: "Draft a reply", action: true };
  if (t.status === "drafted") {
    if (lead || t.assigned_to === user.id) return { label: "Review draft", action: true };
    return { label: `With ${(t.assignee_name || "someone else").split(/\s+/)[0]}`, action: false };
  }
  return { label: "Open", action: true };
}

/** Shows one headline number with its label; `featured` highlights a tile only while its count is above 0 and needs action. */
function Kpi({ label, value, tone = "", featured = false }) {
  return <div className={`tk-kpi${featured ? " featured" : ""}`}><span className="tk-kpi-label">{label}</span><strong className={tone}>{value}</strong></div>;
}

/** Explains an empty or failed list in words, with an optional way out. */
function ListState({ title, children, action, role = "status", tone = "" }) {
  return (
    <div className={`tk-state ${tone}`} role={role}>
      <strong>{title}</strong>
      {children && <span>{children}</span>}
      {action}
    </div>
  );
}

/** The ops ticket list: totals, queue tabs, team load, filters and the table, with a worded state for loading, errors and empty lists. */
function Inbox({ onOpen, user }) {
  const isLead = user.role === "ops_lead";
  const [tab, setTab] = useState(isLead ? "all" : "mine");
  const [assignee, setAssignee] = useState("anyone");   // anyone, me, none, or a user id
  const [category, setCategory] = useState("");
  const { data: team } = useLoad(() => api.team(), [], 30000);
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const [batchActive, setBatchActive] = useState(false);
  const tabRefs = useRef({});
  const { data, error, loading, reload } = useLoad(() => api.tickets(), [], batchActive ? 3000 : 10000);
  const all = data || [];
  const needle = q.trim().toLowerCase().replace(/^#/, "");
  const test = FILTERS.find((f) => f[0] === filter)[2];
  const keyOf = (p) => (p.id === user.id ? "me" : String(p.id));   // the same value for a person's chip and their dropdown option
  const byAssignee = (t) => assignee === "anyone" || (assignee === "me" ? t.assigned_to === user.id
    : assignee === "none" ? t.assigned_to == null : String(t.assigned_to) === assignee);
  const counts = { mine: all.filter((t) => TABS.mine(t, user)).length, needs: all.filter((t) => TABS.needs(t)).length };
  const shown = all.filter((t) => TABS[tab](t, user) && test(t) && byAssignee(t) && (!category || t.category === category) && (!needle
    || `${t.id} ${t.subject} ${t.customer_email} ${t.body || ""}`.toLowerCase().includes(needle)));
  const narrowed = filter !== "all" || assignee !== "anyone" || category !== "" || needle !== "";   // a filter is hiding tickets, so say so
  const clearFilters = () => { setFilter("all"); setAssignee("anyone"); setCategory(""); setQ(""); };
  const tabs = [["mine", "My queue", counts.mine], ["all", "All tickets", null], ...(isLead ? [["needs", "Needs a lead", counts.needs]] : [])];
  const drafts = all.filter(FILTERS[3][2]).length;
  const firstName = (user.display_name || "").split(/\s+/)[0];
  const n = isLead ? counts.needs : counts.mine;
  const roleLine = isLead ? `${n} ticket${n === 1 ? " needs" : "s need"} a lead` : `${n} open ticket${n === 1 ? "" : "s"} assigned to you`;

  // Moves between tabs with the arrow keys, Home and End (the selected tab is the only one in the tab order).
  const onTabKey = (e) => {
    const keys = tabs.map(([k]) => k);
    const at = keys.indexOf(tab);
    const next = { ArrowRight: (at + 1) % keys.length, ArrowLeft: (at - 1 + keys.length) % keys.length, Home: 0, End: keys.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    setTab(keys[next]);
    tabRefs.current[keys[next]]?.focus();
  };

  let empty = null;   // what to say instead of the table, when the list loaded but nothing is shown
  if (data && all.length === 0) {
    empty = <ListState title="No tickets yet.">Create the first one with “+ New ticket”.</ListState>;
  } else if (data && shown.length === 0) {
    empty = narrowed
      ? <ListState title="No tickets match." action={<button className="link" onClick={clearFilters}>Clear filters</button>}>Try a different search or other filters.</ListState>
      : tab === "mine"
        ? <ListState title="Your queue is empty." action={<button onClick={() => setTab("all")}>See all tickets</button>}>Nothing is assigned to you right now.</ListState>
        : tab === "needs"
          ? <ListState title="Nothing needs a lead.">Every open ticket has an owner.</ListState>
          : <ListState title="No tickets match." />;
  }

  return (
    <main className="tk-page">
      <header className="tk-head">
        <div>
          {firstName && <p className="tk-greet">{greeting(new Date().getHours())}, {firstName}</p>}
          <h2>Tickets</h2>
          <p className="subtitle">Analyse with AI, review the drafted reply, approve to send.</p>
          <p className="meta">{ROLE_WORDS[user.role] || "Ops user"} · {roleLine}</p>
        </div>
        <div className="tk-head-actions">
          {isLead && <BacklogTriage pending={all.filter((t) => t.status === "new").length} onActive={setBatchActive} />}
          <button className="ok" onClick={() => setCreating(!creating)}>{creating ? "Close form" : "+ New ticket"}</button>
        </div>
      </header>
      {creating && <NewTicket onCancel={() => setCreating(false)} onCreated={(id) => { setCreating(false); onOpen(id); }} />}
      <div className="tk-kpis" role="group" aria-label="Ticket totals">
        <Kpi label="Open tickets" value={all.filter(isOpen).length} />
        <Kpi label="High priority" value={all.filter(FILTERS[1][2]).length} tone="warn" />
        <Kpi label="Needs analysis" value={all.filter(FILTERS[2][2]).length} />
        <Kpi label="Drafts awaiting approval" value={drafts} featured={drafts > 0} />
        {isLead ? <Kpi label="Needs a lead" value={counts.needs} featured={counts.needs > 0} /> : <Kpi label="Assigned to you" value={counts.mine} />}
      </div>
      <div className="tk-card">
        <div className="tk-tabs" role="tablist" aria-label="Ticket queues" onKeyDown={onTabKey}>
          {tabs.map(([key, label, n]) => (
            <button key={key} role="tab" ref={(el) => { tabRefs.current[key] = el; }} aria-selected={tab === key} tabIndex={tab === key ? 0 : -1}
              className={`tk-tab${tab === key ? " on" : ""}`} onClick={() => setTab(key)}>
              {label}{n !== null && <span className="tk-count">{n}</span>}
            </button>
          ))}
        </div>
        {team && team.length > 0 && (
          <div className="tk-load" role="group" aria-label="Team load">
            <span className="tk-label">Team load</span>
            {team.map((p) => (
              <button key={p.id} className="tk-load-chip" aria-pressed={assignee === keyOf(p)}
                onClick={() => setAssignee(assignee === keyOf(p) ? "anyone" : keyOf(p))}>
                {p.display_name} <strong>{p.open_count}/{p.max_open}</strong>{p.free === 0 && <span className="tk-full"> full</span>}
              </button>
            ))}
          </div>
        )}
        <div className="tk-filters">
          <div className="tk-field tk-search">
            <label className="tk-label" htmlFor="tk-q">Search tickets</label>
            <input id="tk-q" type="search" placeholder="Ticket number, subject or customer" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <div className="tk-field">
            <span className="tk-label" id="tk-show">Show</span>
            <div className="tk-seg" role="group" aria-labelledby="tk-show">
              {FILTERS.map(([key, label]) => (
                <button key={key} className={`tk-seg-btn${filter === key ? " on" : ""}`} aria-pressed={filter === key}
                  onClick={() => setFilter(key)}>{label}</button>
              ))}
            </div>
          </div>
          <div className="tk-selects">
            <div className="tk-field">
              <label className="tk-label" htmlFor="tk-assignee">Assignee</label>
              <select id="tk-assignee" className="tk-select" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                <option value="anyone">Anyone</option><option value="me">Me</option><option value="none">Unassigned</option>
                {(team || []).filter((p) => p.id !== user.id).map((p) => <option key={p.id} value={keyOf(p)}>{p.display_name}</option>)}
              </select>
            </div>
            <div className="tk-field">
              <label className="tk-label" htmlFor="tk-category">Category</label>
              <select id="tk-category" className="tk-select" value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">All categories</option>
                {CATEGORY_LIST.map((c) => <option key={c} value={c}>{cap(c)}</option>)}
              </select>
            </div>
          </div>
        </div>
        {narrowed && shown.length > 0 && (
          <p className="tk-count-line" role="status">
            Showing {shown.length} of {all.length} tickets.{" "}
            <button className="link" onClick={clearFilters}>Clear filters</button>
          </p>
        )}
        {error && !data && (
          <ListState role="alert" tone="bad" title="Couldn't load tickets." action={<button className="ok" onClick={reload}>Try again</button>}>{error}</ListState>
        )}
        {error && data && <p className="error tk-stale" role="alert">Couldn't refresh the list ({error}). Showing the tickets loaded earlier.</p>}
        {loading && !data && !error && (
          <div role="status" className="tk-loading"><span className="tk-label">Loading tickets…</span>
            {[0, 1, 2].map((i) => <span key={i} className="tk-skeleton" aria-hidden="true" />)}</div>
        )}
        {empty}
        {shown.length > 0 && (
          <div className="tk-table-wrap">
            <table className="tk-table">
              <thead><tr>
                <th scope="col" className="c-ticket">Ticket</th><th scope="col" className="c-sum">AI summary</th><th scope="col" className="c-own">Assigned to</th>
                <th scope="col" className="c-pri">Priority</th><th scope="col" className="c-st">Status</th><th scope="col" className="c-next">Next step</th>
              </tr></thead>
              <tbody>
                {shown.map((t) => {
                  const next = nextStep(t, user);
                  return (
                    <tr key={t.id} onClick={() => onOpen(t.id)}>
                      <td className="c-ticket">
                        <button className="link" onClick={(e) => { e.stopPropagation(); onOpen(t.id); }}>{t.subject}</button>
                        <div className="tk-sub">#{t.id} · {t.customer_email} · <span title={fmt(t.created_at)}>{ago(t.created_at)}</span></div>
                        {t.category && <span className="tk-chip chip-neutral">{cap(t.category)}</span>}
                      </td>
                      <td className="c-sum">{t.summary
                        ? <span className="tk-sum" title={t.summary}>{t.summary}</span>
                        : <span className="tk-sum-none">{t.status === "new" ? "Not analysed yet" : "No summary"}</span>}</td>
                      <td className="c-own">{t.assigned_to != null
                        ? <span className="tk-owner"><span className="tk-av" aria-hidden="true">{initials(t.assignee_name)}</span>{t.assignee_name}</span>
                        : isOpen(t) ? <span className="tk-needs" title={unassignedReason(t)}>Needs a lead</span> : "—"}</td>
                      <td className="c-pri">{t.priority ? <span className={`tk-chip chip-${t.priority}`}>{cap(t.priority)}</span> : "—"}
</td>
                      <td className="c-st"><span className={`tk-chip chip-${STATUS_CHIP[t.status] || "neutral"}`}>{LABELS[t.status] || t.status}</span>
                        {aiAnswered(t) && <span className="tk-chip chip-ai">Answered by AI</span>}</td>
                      <td className="c-next">{next.action
                        ? <button className="tk-next" onClick={(e) => { e.stopPropagation(); onOpen(t.id); }}>{next.label}</button>
                        : <span className="tk-next-text">{next.label}</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </main>
  );
}

/** What the AI and the reviewers did on this ticket, oldest first (from the audit log). */
function describeStep(s) {
  const input = (() => { try { return JSON.parse(s.detail || "{}"); } catch { return {}; } })();
  switch (s.action) {
    case "triage": return { title: "Ticket analysed", note: s.outcome };
    case "tool:search_docs": return { title: "Help articles searched", note: [input.query && `“${input.query}”`, s.outcome].filter(Boolean).join(" → ") };
    case "tool:get_customer_history": return { title: "Customer history checked", note: s.outcome };
    case "tool:get_ticket": return { title: "Earlier ticket read", note: s.outcome || (input.ticket_id && `Ticket #${input.ticket_id}`) };
    case "tool:draft_reply": return { title: "Draft written", note: s.outcome || "Saved as pending" };
    case "security_flag": return { title: "Flagged", note: s.outcome };
    case "auto_triage_failed": return { title: "Automatic analysis failed", note: `${s.outcome || "Unknown error"}. Press Analyse ticket to try again.` };
    case "ticket_created": return { title: "Ticket created", note: "" };
    case "photo_check": return { title: "Photo checked by AI", note: s.outcome };
    case "photo_check_draft_attached": return { title: "Photo reply attached as the draft", note: "The AI's reply about the photo is a draft; a person approves it." };
    case "photo_assessment_confirmed": return { title: "Photo assessment confirmed", note: `${s.outcome || ""}` };
    case "photo_assessment_overridden": return { title: "Photo assessment overridden", note: `${s.outcome || ""}` };
    case "live_chat_handed_off": return { title: "Came from live chat: a person answers", note: "The customer pressed Create a ticket in the chat; the chat is shown in the Conversation." };
    case "live_chat_draft_attached": return { title: "Held chat reply attached as the draft", note: "The reply the AI wrote in the chat was held by the reviewer; a person approves it." };
    case "ticket_assigned": return { title: "Assigned", note: (s.outcome || "").replace(/\(claude\)/i, "(AI)") };
    case "needs_lead": return /not configured/.test(s.outcome || "")
      ? { title: "AI analysis is off (no API key).", note: "A lead assigns this ticket by hand." }
      : { title: "Needs a lead", note: s.outcome };
    case "triage_retry": return { title: "Analysis retried", note: s.outcome };
    case "reply_from_docs": return { title: "Draft added from Ask Docs", note: `by ${s.actor}` };
    case "attachment_added": return { title: "Attachment added", note: `by ${s.actor}: ${s.outcome}` };
    case "attachment_deleted": return { title: "Attachment removed", note: `by ${s.actor}` };
    case "attachments_sent": return { title: "Attachments read by the AI", note: s.outcome };
    case "ticket_edited": return { title: "Edited", note: `by ${s.actor}: ${s.outcome}` };
    case "reply_approved": return { title: "Approved", note: `by ${s.actor}` };
    case "reply_rejected": return { title: "Rejected", note: `by ${s.actor}` };
    case "reply_delivery_failed": return { title: "Delivery failed", note: s.detail };
    case "auto_draft_created": return { title: "Drafted by AI", note: s.outcome };
    case "auto_draft_after_reopen": return { title: "Draft prepared for the customer's note", note: s.outcome };
    case "reopen_reanalysed": return { title: "Re-analysed after the customer asked for more help", note: s.outcome };
    case "reopen_reanalysis_failed": return { title: "Re-analysis after the reopen failed", note: s.outcome };
    case "auto_reply_followup_sent": return { title: "AI follow-up sent", note: s.outcome };
    case "auto_draft_skipped": return { title: "No automatic draft", note: s.outcome };
    case "auto_draft_failed": return { title: "Automatic draft failed", note: s.outcome };
    case "reviewer_approved": return { title: s.outcome || "Reviewer agent: approved", note: "" };
    case "reviewer_held": return { title: s.outcome || "Reviewer agent: held", note: "" };
    case "auto_reply_eligible": return { title: "AI reply ready", note: s.outcome };
    case "auto_reply_held": return { title: "AI reply held before sending", note: s.outcome };
    case "auto_reply_sent": return { title: "AI reply sent", note: s.outcome };
    case "auto_reply_sent_now": return { title: "AI reply sent straight away (no hold set)", note: s.outcome };
    case "auto_reply_cancelled": return { title: "AI reply cancelled", note: [s.actor && `by ${s.actor}`, s.outcome].filter(Boolean).join(": ") };
    case "auto_reply_edited": return { title: "AI reply edited", note: `by ${s.actor}` };
    case "auto_reply_blocked": return { title: "Not sent automatically", note: s.outcome };
    case "ticket_reopened": return { title: "Customer asked for more help", note: s.outcome };
    case "ticket_confirmed": return { title: "Customer confirmed it is solved", note: "" };
    case "order_lookup": return { title: "Order looked up", note: s.outcome };
    case "plan_lookup": return { title: "Plan looked up", note: s.outcome };
    case "invoice_lookup": return { title: "Invoice looked up", note: s.outcome };
    case "plan_action_proposed": return { title: "Pause or cancel offered", note: s.outcome };
    case "plan_action_confirmed": return { title: "Plan change confirmed by the customer", note: s.outcome };
    case "plan_action_declined": return { title: "Pause or cancel declined by the customer", note: s.outcome };
    case "plan_action_undone": return { title: "Plan change undone by the customer", note: s.outcome };
    case "plan_action_failed": return { title: "Plan change not made", note: s.outcome };
    case "address_action_proposed": return { title: "Address change offered", note: s.outcome };
    case "address_action_confirmed": return { title: "Address changed by the customer", note: s.outcome };
    case "address_action_declined": return { title: "Address change declined by the customer", note: s.outcome };
    case "address_action_undone": return { title: "Address change undone by the customer", note: s.outcome };
    case "address_action_failed": return { title: "Address change not made", note: s.outcome };
    case "invoice_action_proposed": return { title: "Invoice copy offered", note: s.outcome };
    case "invoice_resent": return { title: "Invoice copy sent to the customer", note: s.outcome };
    case "invoice_action_declined": return { title: "Invoice copy declined by the customer", note: s.outcome };
    case "invoice_send_failed": return { title: "Invoice copy could not be sent", note: s.outcome };
    case "ticket_solved_by_action": return { title: "Solved: the customer confirmed the change", note: "" };
    case "ticket_auto_closed": return { title: "Closed automatically", note: s.outcome };
    default: return { title: s.action.replace(/^tool:/, ""), mono: s.action.startsWith("tool:"), note: s.outcome || "" };
  }
}

function AgentSteps({ steps }) {
  return (
    <div className="card">
      <strong>Agent steps</strong>
      {steps.length === 0 ? <p className="meta">Nothing yet. Analyse the ticket or draft a reply to see what the AI does.</p> : (
        <ol className="steps">
          {steps.map((s) => {
            const d = describeStep(s);
            return (
              <li key={s.id}>
                <div>{d.mono ? <code>{d.title}</code> : <strong>{d.title}</strong>}</div>
                {d.note && <div className="meta">{d.note}</div>}
                <div className="meta" title={fmt(s.created_at)}>{ago(s.created_at)}</div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

// The values the backend accepts for the AI's fields (it checks them again). Status "drafted" is set by drafting, not by hand.
const CATEGORIES = ["billing", "account", "shipping", "technical", "other"];
const PRIORITIES = ["low", "medium", "high", "urgent"];
const MANUAL_STATUSES = ["new", "triaged", "resolved"];

/** Form for correcting a ticket's text, status, category and priority; sends only what changed.
 *  The status is locked while a draft awaits approval; the edit is audited under the signed-in user. */
function EditTicket({ t, hasPending, onSaved, onCancel }) {
  const [f, setF] = useState({ subject: t.subject, body: t.body, status: t.status, category: t.category || "", priority: t.priority || "" });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    const changes = {};
    for (const k of Object.keys(f)) if (f[k] !== (t[k] || "") && f[k] !== "") changes[k] = f[k];
    if (Object.keys(changes).length === 0) { onCancel(); return; }
    setSaving(true);
    setError("");
    try { await api.updateTicket(t.id, changes); await onSaved(); } catch (e) { setError(e.message); setSaving(false); }
  };
  return (
    <div className="card edit-ticket">
      <p className="meta"><strong>Edit ticket</strong></p>
      <label>Subject<input value={f.subject} maxLength={300} onChange={set("subject")} /></label>
      <label>Message<textarea rows={6} value={f.body} maxLength={10000} onChange={set("body")} /></label>
      <div className="edit-row">
        <label>Status
          <select value={f.status} disabled={hasPending} onChange={set("status")}>
            {t.status === "drafted" && <option value="drafted" disabled>Draft ready</option>}
            {t.status === "waiting_customer" && <option value="waiting_customer" disabled>Waiting on customer</option>}
            {MANUAL_STATUSES.map((s) => <option key={s} value={s}>{LABELS[s]}</option>)}
          </select>
        </label>
        <label>Category
          <select value={f.category} onChange={set("category")}>
            {!t.category && <option value="">Not set</option>}
            {CATEGORIES.map((c) => <option key={c} value={c}>{cap(c)}</option>)}
          </select>
        </label>
        <label>Priority
          <select value={f.priority} onChange={set("priority")}>
            {!t.priority && <option value="">Not set</option>}
            {PRIORITIES.map((p) => <option key={p} value={p}>{cap(p)}</option>)}
          </select>
        </label>
      </div>
      {hasPending && <p className="meta">Approve or reject the pending draft before changing the status. Editing the message does not change that draft: use Regenerate for a new one.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions">
        <button className="ok" disabled={saving || !f.subject.trim() || !f.body.trim()} onClick={save}>{saving ? "Saving…" : "Save changes"}</button>
        <button disabled={saving} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

/** The ticket's screenshots and PDFs, with who may read each, and a form to add more. Anyone can open a file; Claude only reads ticked ones. */
function Attachments({ t, onChanged }) {
  const [files, setFiles] = useState([]);
  const [allowAi, setAllowAi] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notes, setNotes] = useState([]);
  const list = t.attachments || [];
  // Adds each chosen file in turn and reports the ones that were refused or that Claude cannot read.
  const add = async () => {
    setBusy(true);
    setError("");
    setNotes([]);
    const problems = [];
    const warnings = [];
    for (const file of files) {
      try {
        const r = await api.addAttachment(t.id, file, allowAi);
        if (r.warning) warnings.push(`${file.name}: ${r.warning}`);
      } catch (x) { problems.push(`${file.name}: ${x.message}`); }
    }
    setFiles([]);
    setAllowAi(false);
    setError(problems.join("; "));
    setNotes(warnings);
    setBusy(false);
    await onChanged();
  };
  const remove = async (a) => {
    if (!window.confirm(`Remove ${a.filename}?`)) return;
    try { await api.deleteAttachment(a.id); await onChanged(); } catch (x) { setError(x.message); }
  };
  const access = (a) => (!a.allow_ai ? "Not shared with the AI" : a.kind === "pdf" && !a.has_text ? "The AI cannot read it (no text, looks like a scan)" : "The AI can read this");
  return (
    <section className="attachments">
      <h3>Attachments</h3>
      {list.length === 0 && <p className="empty">No attachments.</p>}
      <ul>
        {list.map((a) => (
          <li key={a.id}>
            {a.kind === "image" && <img src={`/api/attachments/${a.id}`} alt={a.filename} width="56" height="56" />}
            <span><a href={`/api/attachments/${a.id}`} target="_blank" rel="noreferrer">{a.filename}</a>
              <span className="meta"> · {a.kind === "pdf" ? "PDF" : "image"} · {Math.max(1, Math.round(a.size_bytes / 1024))} KB · {access(a)}</span></span>
            <button className="danger" onClick={() => remove(a)} aria-label={`Remove ${a.filename}`}>Remove</button>
          </li>
        ))}
      </ul>
      <AttachmentPicker files={files} onFiles={setFiles} allowAi={allowAi} onAllowAi={setAllowAi} />
      {files.length > 0 && <div className="actions"><button className="ok" disabled={busy} onClick={add}>{busy ? "Adding…" : "Add"}</button></div>}
      {error && <p className="error" role="alert">{error}</p>}
      {notes.map((n, i) => <p key={i} className="meta" role="status">{n}</p>)}
    </section>
  );
}

/** Shows who owns the ticket, how and why; for the lead or the current assignee it also moves the ticket to someone else with a
 *  required reason. Only the lead can confirm going over someone's capacity, after a warning. */
function AssignmentCard({ t, isLead, onChanged }) {
  const { data: team } = useLoad(() => (t.can_reassign ? api.team() : Promise.resolve([])), [t.id, t.can_reassign]);
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [over, setOver] = useState(null);   // the full person the lead is being asked to confirm
  const owned = t.assigned_to != null;
  const open = t.status !== "resolved";   // a ticket waiting on the customer can still be reassigned
  // The lead sees full people too (to override); a specialist only sees people with a free slot.
  const people = (team || []).filter((p) => p.id !== t.assigned_to && [...p.main, ...p.also].includes(t.category)
    && (p.free > 0 || isLead));
  const send = async (allow) => {
    setBusy(true);
    setError("");
    try {
      await api.reassign(t.id, { assignee_id: Number(to), reason: reason.trim(), allow_over_capacity: allow });
      setTo(""); setReason(""); setOver(null);
      await onChanged();
    } catch (e) {
      const person = (team || []).find((p) => String(p.id) === to);
      if (e.code === "capacity" && isLead && person) setOver(person);
      else setError(e.message);
    }
    setBusy(false);
  };
  const submit = (e) => {
    e.preventDefault();
    if (!to) return setError("Choose who should get this ticket.");
    if (reason.trim().length < 3) return setError("Give a short reason (3 to 300 characters).");
    setOver(null);
    return send(false);
  };
  return (
    <div className="card tk-assign">
      <strong>Assignment</strong>
      <p className="tk-owner-line">
        {owned ? <><span className="tk-av" aria-hidden="true">{initials(t.assignee_name)}</span>{t.assignee_name}</>
          : open ? <span className="tk-needs">Needs a lead</span> : "Nobody was assigned"}
      </p>
      <p className="meta">{owned ? `${SOURCE_WORDS[t.assignment_source] || "Assigned"}${t.assigned_at ? ` · ${ago(t.assigned_at)}` : ""}` : (open ? unassignedReason(t) : "")}</p>
      {owned && t.assignment_reason && <p className="summary">{t.assignment_reason}</p>}
      {t.can_reassign && open && (
        !t.category ? <p className="meta">Analyse the ticket or set its category first; then it can be assigned.</p> : (
          <form className="tk-reassign" onSubmit={submit}>
            <label htmlFor="tk-to">{owned ? "Reassign to" : "Assign to"}</label>
            <select id="tk-to" value={to} onChange={(e) => { setTo(e.target.value); setOver(null); }}>
              <option value="">Choose a person</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.display_name} · {p.open_count}/{p.max_open}{p.free === 0 ? " · full" : ""}</option>)}
            </select>
            <label htmlFor="tk-reason">Reason</label>
            <input id="tk-reason" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why is this person a better fit?" />
            {t.replies.some((r) => r.status === "pending") && <p className="meta">The pending draft stays; the new assignee decides it.</p>}
            {error && <p className="error" role="alert">{error}</p>}
            {over && (
              <p className="warning" role="alert">
                {over.display_name} is at capacity ({over.open_count}/{over.max_open}). Assigning anyway puts them over their limit.
              </p>
            )}
            <div className="actions">
              {over
                ? <button type="button" className="danger" disabled={busy} onClick={() => send(true)}>Assign anyway</button>
                : <button className="ok" disabled={busy}>{owned ? "Reassign" : "Assign"}</button>}
            </div>
          </form>
        )
      )}
    </div>
  );
}

function TicketDetail({ id, onBack, isLead }) {
  // A brand-new ticket is analysed in the background within seconds, so check often until that has happened.
  const [pollMs, setPollMs] = useState(3000);
  const { data: t, error: loadError, reload: reloadTicket } = useLoad(() => api.ticket(id), [id], pollMs);
  const { data: steps, reload: reloadSteps } = useLoad(() => api.steps(id), [id], pollMs);
  const { data: health } = useLoad(() => api.health(), [id]);
  const autoTriage = health?.auto_triage !== false;   // unknown (older backend) counts as on
  const failed = (steps || []).some((s) => s.action === "auto_triage_failed" || s.action === "needs_lead");
  const waiting = autoTriage && !failed && !!t && t.status === "new"
    && Date.now() - new Date(t.created_at + (t.created_at.endsWith("Z") ? "" : "Z")).getTime() < 120000;
  const closeLeft = useCountdown(t?.status === "waiting_customer" ? t.auto_close_seconds_left : null);   // seconds until the waiting ticket closes
  const held = t?.auto_reply_state === "held";   // a held AI reply is about to be sent, so look often
  useEffect(() => { setPollMs(waiting || held || !t ? 3000 : 10000); }, [waiting, held, !!t]); // eslint-disable-line react-hooks/exhaustive-deps
  const reload = async () => { await Promise.all([reloadTicket(), reloadSteps()]); };
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [edit, setEdit] = useState({});
  const [editing, setEditing] = useState(false);

  const run = async (label, fn) => {
    setBusy(label);
    setError("");
    try { await fn(); await reload(); } catch (e) { setError(e.message); }
    setBusy("");
  };
  // Rejects the draft and asks Claude for a new one; asks first if the reviewer has edited this draft, since edits are lost.
  const regenerate = (r) => {
    const edited = edit[r.id] !== undefined && edit[r.id] !== r.draft;
    if (edited && !window.confirm("Discard your edits and have the AI write a new draft?")) return;
    run("regenerate", () => api.regenerate(r.id));
  };
  const back = <button className="link back" onClick={onBack}>← All tickets</button>;
  const inCard = (r) => r.source === "ai" && ["held", "sending", "sent"].includes(r.status);   // shown on the AI reply card instead
  const canDecide = t?.can_decide !== false;   // the server decides; a response without the flag (older backend) leaves the buttons on
  if (loadError) return <main>{back}<p className="error">{loadError}</p></main>;
  if (!t) return <main>{back}<p className="meta">Loading…</p></main>;
  return (
    <main>
      {back}
      <div className="detail-title">
        <h2>#{t.id} · {t.subject}</h2>
        {t.priority && <Badge kind={`p-${t.priority}`}>{cap(t.priority)}</Badge>}
        {t.category && <Badge>{cap(t.category)}</Badge>}
        {aiAnswered(t) && <span className="tk-chip chip-ai">Answered by AI</span>}
      </div>
      <p className="meta">{t.customer_email} · opened {ago(t.created_at)}</p>
      {t.status === "waiting_customer" && (
        <p className="meta tk-close-line" role="timer" aria-live="off">
          Waiting on the customer. {closeLeft != null ? <>Auto-closes in <strong>{clock(closeLeft)}</strong>.</> : null}
        </p>
      )}
      {t.reopened_at && !["resolved", "waiting_customer"].includes(t.status) && (
        <section className="card tk-reopened" aria-label="Customer reopened">
          <h3>Customer asked for more help</h3>
          {t.reopen_note ? <p>Customer says: “{t.reopen_note}”</p> : <p className="meta">They did not add a note.</p>}
          {(t.notes || []).length > 1 && <p className="meta">{t.notes.length} notes so far; all are shown in the Conversation.</p>}
        </section>
      )}
      <PhotoAssessments t={t} onChanged={reload} />
      <div className="detail-grid">
        <div>
          {editing ? (
            <EditTicket t={t} hasPending={t.replies.some((r) => r.status === "pending")}
              onCancel={() => setEditing(false)} onSaved={async () => { await reload(); setEditing(false); }} />
          ) : (
            <Conversation t={t} steps={steps || []} onEdit={() => setEditing(true)}>
              {t.replies.filter((r) => r.status === "pending").map((r) => (
                <div key={r.id} className="card draft pending">
                  <div className="draft-head">
                    <strong>Draft, not sent</strong>
                    <span className="meta">{t.reopened_at && t.auto_draft_state === "drafted" && r.id === t.auto_draft_reply_id ? "Draft prepared for the customer's note, waiting for your approval"
                      : t.auto_draft_state === "drafted" && r.id === t.auto_draft_reply_id ? "Drafted by AI, waiting for your approval" : "Draft reply by AI · awaiting your approval"}</span>
                  </div>
                  {t.reopened_at && t.auto_draft_state === "drafted" && r.id === t.auto_draft_reply_id && t.auto_draft_reason && <p className="meta">{t.auto_draft_reason}</p>}
                  <textarea rows={9} aria-label="Draft reply" value={edit[r.id] ?? r.draft}
                    onChange={(e) => setEdit({ ...edit, [r.id]: e.target.value })} />
                  <div className="actions">
                    <button className="ok" disabled={!!busy || !canDecide}
                      onClick={() => run("approve", () => api.approve(r.id, edit[r.id] ?? null))}>
                      Approve &amp; send</button>
                    <button className="danger" disabled={!!busy || !canDecide}
                      onClick={() => run("reject", () => api.reject(r.id))}>Reject</button>
                    <button disabled={!!busy || !canDecide} title="Reject this draft and have the AI write a new one"
                      onClick={() => regenerate(r)}>{busy === "regenerate" ? "Drafting…" : "Regenerate"}</button>
                  </div>
                  {!canDecide && (
                    <p className="meta" role="status">
                      {t.assigned_to != null ? `Only ${t.assignee_name} or the ops lead can approve this draft.` : "Only the ops lead can approve this draft until someone is assigned."}
                    </p>
                  )}
                </div>
              ))}
              {!t.replies.some((r) => r.status === "pending") && !t.replies.some((r) => !inCard(r) && r.status === "sent") && (
                <p className="empty">No drafts yet. “Draft reply” asks the AI to search the documents and write one for you to review.</p>
              )}
            </Conversation>
          )}
          {t.security_flags?.length > 0 && (
            <p className="warning" role="alert">
              ⚠ This ticket may be trying to instruct the AI: it {t.security_flags.join("; it ")}. Read any draft carefully before approving.
            </p>
          )}
          <div className="actions">
            <button disabled={!!busy} onClick={() => run("triage", () => api.triage(id))}>
              {busy === "triage" ? "Analysing…" : "Analyse ticket"}
            </button>
            <button disabled={!!busy} onClick={() => run("draft", () => api.draft(id))}>
              {busy === "draft" ? "Drafting…" : "Draft reply"}
            </button>
          </div>
          {error && <p className="error">{error}</p>}
          {t.auto_draft_state === "drafting" && t.status !== "resolved" && <p className="meta" role="status">Preparing a draft{t.reopened_at ? " for the customer's note" : ""}…</p>}
          {["skipped", "failed"].includes(t.auto_draft_state) && t.status !== "resolved" && t.auto_draft_reason && (
            <p className="meta" role="status">{t.auto_draft_reason}{t.auto_draft_state === "failed" ? ". Press Draft reply to try again." : ""}</p>
          )}
          <Attachments t={t} onChanged={reload} />
          <AiReplyCard t={t} canDecide={canDecide} onChanged={reload} />
          <CustomerActions t={t} />
        </div>
        <aside>
          <AssignmentCard t={t} isLead={isLead} onChanged={reload} />
          <div className="card">
            <strong>AI analysis</strong>
            {t.category || t.priority ? (
              <dl className="facts">
                <div><dt>Category</dt><dd>{cap(t.category) || "—"}</dd></div>
                <div><dt>Priority</dt><dd className={isHigh(t) ? "warn" : ""}>{cap(t.priority) || "—"}</dd></div>
                <div><dt>Status</dt><dd>{LABELS[t.status] || t.status}</dd></div>
              </dl>
            ) : <p className="meta">{waiting ? "Analysis is running automatically…" : (autoTriage ? "Not analysed yet. Press “Analyse ticket” to classify it." : "Not analysed yet. Automatic analysis is off: press “Analyse ticket” to classify it.")}</p>}
            {t.summary && <p className="summary">{t.summary}</p>}
          </div>
          <AgentSteps steps={steps || []} />
          <p className="guardrails">
            Guardrails: emails, phone numbers and card numbers are masked before text reaches the AI · ticket text is
            treated as data, not instructions · a person approves every reply, except simple questions answered from the help guides and actions the customer confirms themselves.
          </p>
        </aside>
      </div>
    </main>
  );
}

export default function Tickets({ user, openId = null, onOpened }) {
  const [sel, setSel] = useState(openId);   // another page can open a specific ticket (for example Ask Docs after adding a draft)
  useEffect(() => { if (openId) onOpened?.(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return sel
    ? <TicketDetail key={sel} id={sel} onBack={() => setSel(null)} isLead={user.role === "ops_lead"} />
    : <Inbox onOpen={setSel} user={user} />;
}
