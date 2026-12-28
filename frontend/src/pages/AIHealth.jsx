import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { fmt, useLoad } from "../hooks.js";

export const PERIODS = [["today", "Today (UTC)"], ["7d", "Last 7 days (UTC)"], ["30d", "Last 30 days (UTC)"]];
const LIGHT_TEXT = { green: "On target", amber: "Needs a look", red: "Needs attention", info: "No target" };
const GROUPS = ["Quality", "Efficiency", "Safety"];

/** Writes a number with thousands separators (227,905); a missing number shows a dash. */
export const count = (n) => (n == null ? "–" : Number(n).toLocaleString("en-US", { maximumFractionDigits: 2 }));

/** Writes dollars to 2 decimals with thousands separators ($1.65). */
export const money = (v) => `$${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** Formats a tile's number with its unit (percent, seconds, dollars or a plain count); a missing number shows a dash. */
export function show(value, unit) {
  if (value == null) return "–";
  if (unit === "%") return `${count(value)}%`;
  if (unit === "s") return `${count(value)} s`;
  if (unit === "$") return money(value);
  return count(value);
}

/** Words the target a light was judged against, for the hover text ("Green up to 15%, amber up to 25%, red above"). */
export function thresholdText(t) {
  const { amber, red, direction } = t.threshold;
  if (amber == null) return `${t.what} There is no target for this number, so it never shows a colour.`;
  const u = (v) => show(v, t.unit);
  return direction === "lower" ? `${t.what} Green up to ${u(amber)}, amber up to ${u(red)}, red above ${u(red)}.` : `${t.what} Green from ${u(amber)} up, amber down to ${u(red)}, red below ${u(red)}.`;
}

/** Words the count behind a tile's number ("2 of 9"), which differs by metric (edits, tickets, tokens, dollars). */
export function countText(t) {
  const d = t.detail || {};
  if (t.key === "edit_rate") return t.sample ? `${count(d.unchanged)} unchanged · ${count(d.edited)} edited · ${count(d.rejected)} rejected` : "";
  if (t.key === "spend_vs_cap") return t.value == null ? "" : `${money(d.spent)} of ${money(d.cap)} cap`;
  if (t.key === "cache_hit_rate") return t.sample ? `${count(t.num ?? 0)} of ${count(d.tokens)} input tokens` : "";
  if (t.key === "guardrails") return t.value ? `${count(d.injection)} injection · ${count(d.wording)} wording · ${count(d.vendor)} vendor name · ${count(d.holds)} reviewer holds` : "";
  if (t.key === "latency_p95") return t.sample ? `${count(t.sample)} calls · median ${count(d.median)} s` : "";
  if (t.key.startsWith("cost_per")) return t.sample ? `${count(t.sample)} case${t.sample === 1 ? "" : "s"}` : "";
  return t.num == null ? "" : `${count(t.num)} of ${count(t.sample)}`;
}

/** Words the change from the previous period, or says why there is nothing to compare with. */
export function changeText(t) {
  if (t.previous_small) return "Previous period too small to compare";
  if (t.change == null) return "No previous period to compare";
  if (t.change === 0) return "No change vs the previous period";
  return `${t.change > 0 ? "▲" : "▼"} ${show(Math.abs(t.change), t.unit === "%" ? "" : t.unit)}${t.unit === "%" ? " pts" : ""} vs the previous period`;
}

/** One metric: its light (always with words), number, count, change vs the previous period; clicking opens the cases behind it. */
function Tile({ t, active, onOpen }) {
  return (
    <button type="button" className={`ah-tile ah-${t.light}${active ? " active" : ""}`} title={thresholdText(t)} aria-label={`${t.label}: ${show(t.value, t.unit)}. ${LIGHT_TEXT[t.light]}`} onClick={() => onOpen(t.key)}>
      <span className="ah-label">{t.label}</span>
      <span className="ah-number">{show(t.value, t.unit)}</span>
      <span className="ah-light">{LIGHT_TEXT[t.light]}</span>
      <span className="ah-count">{countText(t)}</span>
      <span className="ah-change">{changeText(t)}</span>
    </button>
  );
}

/** The cases behind one tile, each with the ticket to open when it has one. */
function Examples({ metric, label, period, onOpenTicket, onClose }) {
  const { data, error } = useLoad(() => api.aiHealthExamples(metric, period), [metric, period]);
  return (
    <section className="card ah-examples" aria-label={`Examples: ${label}`}>
      <div className="ah-examples-head"><h3>{label}: examples</h3><button type="button" onClick={onClose}>Close</button></div>
      {error && <p className="error" role="alert">{error}</p>}
      {data && data.examples.length === 0 && <p className="meta">Nothing to show for this period.</p>}
      {data && data.examples.length > 0 && (
        <ul>{data.examples.map((e, i) => (
          <li key={i}><strong>{e.title}</strong> <span className="meta">{fmt(e.at)}</span>
            {e.text && <p>{e.text}</p>}
            {e.ticket_id && <button type="button" className="link" onClick={() => onOpenTicket(e.ticket_id)}>Open ticket #{e.ticket_id}</button>}
          </li>))}
        </ul>
      )}
    </section>
  );
}

/** The AI Health page: a one-line summary, traffic-light tiles by group, the prompt-version table and the top reasons; read-only. */
export default function AIHealth({ onOpenTicket = () => {} }) {
  const [period, setPeriod] = useState("7d");
  const [open, setOpen] = useState(null);
  const { data, error, loading } = useLoad(() => api.aiHealth(period), [period]);
  const label = (k) => data.tiles.find((t) => t.key === k)?.label || k;
  return (
    <div className="ah-page">
      <PageHeader title="AI Health" subtitle="Is the AI's quality, cost, speed and safety on target? Team-level numbers, never per person.">
        <div className="usage-ranges" role="group" aria-label="Period">
          {PERIODS.map(([k, name]) => <button key={k} type="button" className={period === k ? "primary" : ""} aria-pressed={period === k} onClick={() => { setPeriod(k); setOpen(null); }}>{name}</button>)}
        </div>
      </PageHeader>
      {error && <p className="error" role="alert">{error}</p>}
      {loading && !data && <p className="meta">Loading…</p>}
      {data && (
        <>
          <p className={`ah-summary ${data.attention.length ? "bad" : data.summary === "AI is healthy" ? "ok" : ""}`} role="status">{data.summary}</p>
          <p className="meta">{data.label}. A number appears once it has at least {data.min_sample} cases. Hover a tile for its target; click it to see the cases.</p>
          {data.empty && <div className="card ah-empty"><h3>No AI activity in this period yet</h3><p>This page fills in as the AI triages tickets, drafts and answers replies, answers chats and checks photos. Send a few test tickets or chats, or pick a longer period.</p></div>}
          {GROUPS.map((g) => {
            const wait = data.waiting.filter((t) => t.group === g);
            const note = wait.some((t) => t.key === "edit_rate") && data.measuring_since ? ` Edits are measured since ${data.measuring_since}.` : "";
            return (
              <section key={g} aria-label={g}>
                <h3 className="ah-group">{g}</h3>
                <div className="ah-tiles">{data.tiles.filter((t) => t.group === g).map((t) => <Tile key={t.key} t={t} active={open === t.key} onOpen={(k) => setOpen(open === k ? null : k)} />)}</div>
                {wait.length > 0 && <p className="ah-waiting">Waiting for more data: {wait.map((t) => t.label).join(", ")}.{note}</p>}
              </section>
            );
          })}
          {open && <Examples metric={open} label={label(open)} period={period} onOpenTicket={onOpenTicket} onClose={() => setOpen(null)} />}
          <div className="ah-lists">
            <section className="card" aria-label="By prompt version">
              <h3>By prompt version</h3>
              <p className="meta">The same quality number split by the prompt version that produced it, so a prompt change shows as better or worse.</p>
              {data.by_version.length === 0 ? <p className="meta">No cases in this period.</p> : (
                <table><thead><tr><th>Area</th><th>Prompt</th><th>Version</th><th>Cases</th><th>Measure</th><th>Share</th></tr></thead>
                  <tbody>{data.by_version.map((r) => <tr key={`${r.prompt}-${r.version}`}><td>{r.area}</td><td>{r.prompt}</td><td>{r.version}</td><td>{r.cases}</td><td>{r.measure}</td><td>{show(r.value, "%")}</td></tr>)}</tbody></table>
              )}
            </section>
            <section className="card" aria-label="Top hold reasons">
              <h3>Top hold reasons</h3>
              {data.hold_reasons.length === 0 ? <p className="meta">The reviewer held nothing in this period.</p> : <ul className="ah-reasons">{data.hold_reasons.map((r) => <li key={r.reason}>{r.reason}<strong>{r.count}</strong></li>)}</ul>}
              <h3>Top hand-off reasons</h3>
              {data.handoff_reasons.length === 0 ? <p className="meta">No hand-offs in this period.</p> : <ul className="ah-reasons">{data.handoff_reasons.map((r) => <li key={r.reason}>{r.reason}<strong>{r.count}</strong></li>)}</ul>}
            </section>
          </div>
          {data.response_times.length > 0 && (
            <section className="card" aria-label="Response time by feature">
              <h3>Response time by feature</h3>
              <table><thead><tr><th>Feature</th><th>Calls</th><th>Errors</th><th>Median</th><th>Slowest 5%</th></tr></thead>
                <tbody>{data.response_times.map((r) => <tr key={r.feature}><td>{r.feature}</td><td>{r.calls}</td><td>{r.errors}</td><td>{show(r.median_s, "s")}</td><td>{show(r.p95_s, "s")}</td></tr>)}</tbody></table>
            </section>
          )}
        </>
      )}
    </div>
  );
}
