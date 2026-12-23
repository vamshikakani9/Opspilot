import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import { useLoad } from "../hooks.js";
import { OTHER, RANGES, compact, featureColour, featureName, friendlyError, inRange, money, seconds } from "../usageFormat.js";

const READ = "#5b3df5";
const WRITTEN = "#c4b5fd";
const REUSED = "#d1d5db";
const SEGMENTS = ["Tokens read (input)", "Tokens written (output)", "Reused (cached, cheaper)"];
const pending = new Map();

/** Asks for the usage summary of a range, sharing one request while the same range is still loading (so a re-mount never asks twice). */
function loadUsage(days) {
  if (!pending.has(days)) pending.set(days, api.usage(days).finally(() => pending.delete(days)));
  return pending.get(days);
}

/** Builds the token bars: read, written, and the reused (cached) rest, so each bar adds up to the feature's total (never negative). */
export function tokenRows(features) {
  return features.map((f) => {
    const read = Number(f.input_tokens) || 0;
    const written = Number(f.output_tokens) || 0;
    return { name: f.name, [SEGMENTS[0]]: read, [SEGMENTS[1]]: written, [SEGMENTS[2]]: Math.max(0, (Number(f.total_tokens) || 0) - read - written), "All tokens": Number(f.total_tokens) || 0 };
  });
}

/** Returns round axis ticks from 0 up to the next whole number above the largest value (every 1, 2, 5... seconds as the range grows). */
export function speedTicks(max) {
  const top = Math.max(1, Math.ceil(max));
  const step = top <= 8 ? 1 : top <= 16 ? 2 : Math.ceil(top / 8 / 5) * 5;
  const ticks = [];
  for (let v = 0; v < top + step; v += step) { ticks.push(v); if (v >= top) break; }
  return ticks;
}

/** Gives a horizontal chart enough height for its rows so feature names stay readable. */
const rowsHeight = (n) => Math.max(200, n * 46 + 70);

/** Groups cost by feature name into at most 6 slices, putting the rest under "Other". */
export function donutSlices(byFeature) {
  const rows = byFeature.map((r) => ({ name: featureName(r.feature), value: Number(r.cost_usd) || 0 })).filter((r) => r.value > 0)
    .sort((a, b) => b.value - a.value);
  if (rows.length <= 6) return rows;
  const rest = rows.slice(5).reduce((sum, r) => sum + r.value, 0);
  return [...rows.slice(0, 5), { name: OTHER, value: rest }];
}

/** Pivots per-day, per-feature cost into one row per day, listing every day of the range (a day with no requests costs $0). */
export function dailyRows(daily, byDayFeature, days = 0, now = Date.now()) {
  const rows = new Map(daily.map((d) => [d.day, { day: d.day }]));
  for (let i = 0; i < days; i += 1) {
    const day = new Date(now - i * 86400000).toISOString().slice(0, 10);
    if (!rows.has(day)) rows.set(day, { day });
  }
  for (const r of byDayFeature) {
    const row = rows.get(r.day) || { day: r.day };
    const name = featureName(r.feature);
    row[name] = (row[name] || 0) + (Number(r.cost_usd) || 0);
    rows.set(r.day, row);
  }
  return [...rows.values()].sort((x, y) => x.day.localeCompare(y.day));
}

/** Shows one chart card: a title, a plain caption, and the chart or an empty note. */
function ChartCard({ title, caption, children }) {
  return (
    <section className="usage-card" aria-label={title}>
      <h3>{title}</h3>
      <p className="meta">{caption}</p>
      {children}
    </section>
  );
}

/** Draws a chart box with a fixed height that fills the card's width. */
function Box({ children, height = 260 }) {
  return <div className="usage-box"><ResponsiveContainer width="100%" height={height}>{children}</ResponsiveContainer></div>;
}

/** Shows the usage tooltip: the label and one line per series. */
function Tip({ active, payload, label, format }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="usage-tip">
      <strong>{label}</strong>
      {payload.map((p) => <div key={p.name}><span style={{ color: p.color || p.payload?.fill }}>●</span> {p.name}: {format(p.value)}</div>)}
    </div>
  );
}

export default function Usage() {
  const [days, setDays] = useState(7);
  const [details, setDetails] = useState(false);
  const [showErrors, setShowErrors] = useState(false);
  const { data: s, error, loading } = useLoad(() => loadUsage(days), [days], 30000);
  if (error) return <main><p className="error">{error}</p></main>;
  if (loading && !s) return <main><p className="meta">Loading…</p></main>;

  const t = s.totals;
  const features = s.by_feature.map((r) => ({ ...r, name: featureName(r.feature) }));
  const slices = donutSlices(s.by_feature);
  const total = slices.reduce((sum, r) => sum + r.value, 0);
  const perDay = dailyRows(s.daily, s.daily_by_feature || [], days);
  const names = [...new Set(features.map((f) => f.name))];
  const split = features.length > 0 && features.every((f) => f.input_tokens !== undefined);
  const tokens = tokenRows(features);
  const speedRows = features.map((f) => ({ name: f.name, seconds: Number(((Number(f.avg_latency_ms) || 0) / 1000).toFixed(2)) }));
  const ticks = speedTicks(Math.max(0, ...speedRows.map((r) => r.seconds)));
  const tickets = s.tickets_created || 0;
  const success = t.requests ? Math.round(((t.requests - t.errors) / t.requests) * 1000) / 10 : 100;
  const errors = s.recent_errors.filter((e) => inRange(e.created_at, days));
  const cards = [
    ["Total AI cost", money(t.cost_usd), "What the AI cost in this period"],
    ["Average cost per ticket", tickets ? money(t.cost_usd / tickets) : "–", tickets ? `Total cost ÷ ${tickets} tickets created` : "No tickets were created in this period"],
    ["AI requests", t.requests.toLocaleString(), "Times the AI was asked to do something"],
    ["Tokens used", compact(t.total_tokens), "Words the AI read and wrote, roughly"],
    ["Average response time", seconds(t.avg_latency_ms), "How long the AI takes to answer"],
    ["Success rate", `${success}%`, "Requests that worked first time"],
  ];

  return (
    <main className="usage-page">
      <PageHeader title="AI usage" subtitle="What the AI costs, how much it reads and writes, and how fast it answers — recorded for every request.">
        <div className="usage-ranges" role="group" aria-label="Period">
          {RANGES.map(([d, label]) => (
            <button key={d} className={`chip${days === d ? " on" : ""}`} aria-pressed={days === d} onClick={() => setDays(d)}>{label}</button>
          ))}
        </div>
      </PageHeader>

      {t.requests === 0 ? (
        <p className="usage-empty">No AI requests in this period</p>
      ) : (<>
        <div className="usage-cards">
          {cards.map(([k, v, c]) => <div key={k} className="stat"><div className="meta">{k}</div><strong>{v}</strong><div className="meta">{c}</div></div>)}
        </div>

        <div className="usage-grid">
          <ChartCard title="Where the money goes" caption="Share of the AI cost by feature.">
            {slices.length === 0 ? <p className="meta">No cost recorded in this period.</p> : (
              <div className="usage-donut">
                <Box height={240}>
                  <PieChart>
                    <Pie data={slices} dataKey="value" nameKey="name" innerRadius={60} outerRadius={100} paddingAngle={2}>
                      {slices.map((r) => <Cell key={r.name} fill={featureColour(r.name)} />)}
                    </Pie>
                    <Tooltip content={<Tip format={money} />} />
                  </PieChart>
                </Box>
                <ul className="usage-legend">
                  {slices.map((r) => (
                    <li key={r.name}><span className="usage-dot" style={{ background: featureColour(r.name) }} />{r.name}
                      <strong>{Math.round((r.value / total) * 100)}% · {money(r.value)}</strong></li>))}
                </ul>
              </div>)}
          </ChartCard>

          <ChartCard title="Cost per day" caption="What the AI cost each day, split by feature.">
            <Box height={300}>
              <BarChart data={perDay} margin={{ top: 16, right: 12, bottom: 4, left: 8 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="day" tickFormatter={(d) => d.slice(5)} interval="preserveStartEnd" height={40} label={{ value: "Day (month-day)", position: "insideBottom", offset: 0 }} />
                <YAxis tickFormatter={money} width={64} label={{ value: "Cost ($)", angle: -90, position: "insideLeft" }} />
                <Tooltip content={<Tip format={money} />} />
                <Legend verticalAlign="bottom" wrapperStyle={{ paddingTop: 8 }} />
                {names.map((n) => <Bar key={n} dataKey={n} stackId="cost" fill={featureColour(n)} />)}
              </BarChart>
            </Box>
          </ChartCard>

          <ChartCard title="Tokens by feature" caption={split ? "Tokens are roughly the words the AI read (input) and wrote (output). Reused tokens are text the AI had already seen and could take from its memory (cached), which costs less. The bars add up to all tokens used." : "Tokens used by each feature: roughly the words the AI read and wrote."}>
            <Box height={rowsHeight(tokens.length)}>
              <BarChart data={tokens} layout="vertical" margin={{ top: 8, right: 16, bottom: 4, left: 8 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                <XAxis type="number" tickFormatter={compact} height={40} label={{ value: "Tokens", position: "insideBottom", offset: 0 }} />
                <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 13 }} />
                <Tooltip content={<Tip format={(v) => Number(v).toLocaleString()} />} />
                {split ? (<>
                  <Legend verticalAlign="bottom" wrapperStyle={{ paddingTop: 8 }} />
                  <Bar dataKey={SEGMENTS[0]} stackId="tok" fill={READ} />
                  <Bar dataKey={SEGMENTS[1]} stackId="tok" fill={WRITTEN} />
                  <Bar dataKey={SEGMENTS[2]} stackId="tok" fill={REUSED} />
                </>) : <Bar dataKey="All tokens" fill={READ} />}
              </BarChart>
            </Box>
          </ChartCard>

          <ChartCard title="Speed by feature" caption="Average seconds the AI took to answer, by feature.">
            <Box height={rowsHeight(speedRows.length)}>
              <BarChart data={speedRows} layout="vertical" margin={{ top: 8, right: 24, bottom: 4, left: 8 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                <XAxis type="number" domain={[0, ticks[ticks.length - 1]]} ticks={ticks} height={40} label={{ value: "Seconds", position: "insideBottom", offset: 0 }} />
                <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 13 }} />
                <Tooltip content={<Tip format={(v) => `${v} s`} />} />
                <Bar dataKey="seconds" name="Average time" fill={READ}>
                  {speedRows.map((r) => <Cell key={r.name} fill={featureColour(r.name)} />)}
                </Bar>
              </BarChart>
            </Box>
          </ChartCard>
        </div>
      </>)}

      <button className="chip" aria-expanded={details} onClick={() => setDetails(!details)}>{details ? "Hide details" : "Show details"}</button>
      {details && (<div className="usage-details">
        <h3>By feature</h3>
        <table><thead><tr><th>Feature</th><th>Requests</th><th>Tokens</th><th>Cost</th><th>Avg seconds</th><th>Errors</th></tr></thead>
          <tbody>{features.map((r) => (
            <tr key={r.feature}><td>{r.name}</td><td>{r.requests}</td><td>{r.total_tokens.toLocaleString()}</td>
              <td>{money(r.cost_usd)}</td><td>{seconds(r.avg_latency_ms)}</td><td>{r.errors}</td></tr>))}</tbody></table>
        <h3>Daily</h3>
        <table><thead><tr><th>Day</th><th>Requests</th><th>Tokens</th><th>Cost</th></tr></thead>
          <tbody>{s.daily.map((r) => (
            <tr key={r.day}><td>{r.day}</td><td>{r.requests}</td><td>{r.total_tokens.toLocaleString()}</td><td>{money(r.cost_usd)}</td></tr>))}</tbody></table>
      </div>)}

      {errors.length > 0 && (<div className="usage-errors">
        <button className="chip" aria-expanded={showErrors} onClick={() => setShowErrors(!showErrors)}>Show errors ({errors.length})</button>
        {showErrors && <ul>{errors.map((e, i) => (
          <li key={i} className="error" title={e.error}>{String(e.created_at).slice(0, 16)} · {featureName(e.feature)}: {friendlyError(e.error)}</li>))}</ul>}
      </div>)}
    </main>
  );
}
