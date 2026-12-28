import { Bar, BarChart, CartesianGrid, Cell, LabelList, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { useLoad } from "../hooks.js";
import { OTHER_COLOUR, compact } from "../usageFormat.js";

const CATEGORY_COLOURS = { Billing: "#5b3df5", Account: "#8b5cf6", Shipping: "#c084fc", Technical: "#2e1a8f", Other: OTHER_COLOUR };
const HANDLED_COLOURS = { "Answered by AI": "#5b3df5", "Self-service": "#c084fc", "Handled by a person": "#2e1a8f" };
const BAR = "#5b3df5";
const UPDATED = "Updated just now";

/** Shows one At-a-glance card: title, one-line caption, the chart (or "No tickets yet"), and the updated note. */
function Card({ title, caption, empty, children }) {
  return (
    <section className="usage-card" aria-label={title}>
      <h3>{title}</h3>
      <p className="meta">{caption}</p>
      {empty ? <p className="usage-empty-chart">No tickets yet</p> : children}
      <p className="meta glance-updated">{UPDATED}</p>
    </section>
  );
}

/** Draws a chart box of a given height that fills the card's width. */
function Box({ height, children }) {
  return <div className="usage-box"><ResponsiveContainer width="100%" height={height}>{children}</ResponsiveContainer></div>;
}

/** Draws a bar's count just after its end, also for a zero-length bar (so "0" shows for a person with no open tickets). */
function CountLabel({ x, y, width, height, value }) {
  return <text x={Number(x) + Math.max(Number(width) || 0, 0) + 6} y={Number(y) + Number(height) / 2} dominantBaseline="middle" fontSize={13} fill="#111827">{value}</text>;
}

/** Returns the share of a count in a total as a whole percent. */
const pct = (n, total) => (total ? Math.round((n / total) * 100) : 0);

/** Shows the Photo checks tile: how many AI photo checks, the share that looked like a manufacturing defect, and how staff decided (confirmed vs overridden). */
function PhotoTile({ p }) {
  const show = (v) => (v == null ? "–" : `${v}%`);
  return (
    <section className="usage-card photo-tile" aria-label="Photo checks">
      <h3>Photo checks</h3>
      <p className="meta">Customer photos the AI looked at, and what the team decided.</p>
      {p.count === 0 ? <p className="usage-empty-chart">No photo checks yet</p> : (
        <div className="photo-stats">
          <div><strong>{p.count}</strong><span>photo checks</span></div>
          <div><strong>{show(p.pct_defect)}</strong><span>likely defect</span></div>
          <div><strong>{show(p.pct_confirmed)}</strong><span>confirmed by staff</span></div>
          <div><strong>{show(p.pct_overridden)}</strong><span>overridden by staff</span></div>
        </div>
      )}
      {p.count > 0 && <p className="meta">{p.decided} of {p.count} checks have a staff decision.</p>}
      <p className="meta glance-updated">{UPDATED}</p>
    </section>
  );
}

/** Shows the four read-only overview charts for the Analytics page; loads once when the page opens, with no AI call. */
export default function AnalyticsOverview() {
  const { data: o, error, loading } = useLoad(() => api.analyticsOverview(), []);
  if (error) return <p className="meta">The overview could not be loaded.</p>;
  if (loading && !o) return <p className="meta">Loading the overview…</p>;
  if (!o) return null;
  const none = !o.total_tickets;
  const handledTotal = o.handled.reduce((sum, h) => sum + h.count, 0);
  const handled = o.handled.map((h) => ({ ...h, label: `${h.count} (${pct(h.count, handledTotal)}%)` }));
  const members = o.open_by_member;
  const days = o.per_day.map((d) => ({ ...d, label: d.day.slice(5) }));
  const memberHeight = Math.max(200, members.length * 40 + 60);
  return (
    <div className="glance">
      <h3 className="glance-title">At a glance</h3>
      <div className="usage-grid">
        <Card title="Tickets by category" caption="All tickets so far, by what they are about." empty={none}>
          <div className="usage-donut">
            <Box height={220}>
              <PieChart>
                <Pie data={o.categories} dataKey="count" nameKey="name" innerRadius={55} outerRadius={92} paddingAngle={2}>
                  {o.categories.map((c) => <Cell key={c.name} fill={CATEGORY_COLOURS[c.name] || OTHER_COLOUR} />)}
                </Pie>
                <Tooltip />
              </PieChart>
            </Box>
            <ul className="usage-legend">
              {o.categories.map((c) => (
                <li key={c.name}><span className="usage-dot" style={{ background: CATEGORY_COLOURS[c.name] || OTHER_COLOUR }} />{c.name}
                  <strong>{pct(c.count, o.total_tickets)}% · {c.count}</strong></li>))}
            </ul>
          </div>
        </Card>

        <Card title="How tickets were handled" caption="Answered or resolved tickets. Self-service: an order, password, plan, address or invoice request the AI handled itself. Answered by AI: answered automatically, including the fixed off-topic and test replies." empty={handledTotal === 0}>
          <Box height={220}>
            <BarChart data={handled} margin={{ top: 22, right: 12, bottom: 4, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="name" height={34} />
              <YAxis allowDecimals={false} tickFormatter={compact} width={48} label={{ value: "Tickets", angle: -90, position: "insideLeft" }} />
              <Tooltip />
              <Bar dataKey="count" name="Tickets" isAnimationActive={false} minPointSize={2}>
                {handled.map((h) => <Cell key={h.name} fill={HANDLED_COLOURS[h.name]} />)}
                <LabelList dataKey="label" position="top" />
              </Bar>
            </BarChart>
          </Box>
        </Card>

        <Card title="Open tickets per team member" caption="Tickets not yet resolved, by who they are assigned to." empty={none}>
          <Box height={memberHeight}>
            <BarChart data={members} layout="vertical" margin={{ top: 8, right: 24, bottom: 4, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" horizontal={false} />
              <XAxis type="number" allowDecimals={false} height={36} label={{ value: "Open tickets", position: "insideBottom", offset: 0 }} />
              <YAxis type="category" dataKey="name" width={130} tick={{ fontSize: 13 }} />
              <Tooltip />
              <Bar dataKey="count" name="Open tickets" fill={BAR} isAnimationActive={false} minPointSize={2}>
                {members.map((m) => <Cell key={m.name} fill={m.name === "Unassigned" ? OTHER_COLOUR : BAR} />)}
                <LabelList dataKey="count" content={CountLabel} />
              </Bar>
            </BarChart>
          </Box>
        </Card>

        <Card title="Tickets per day" caption="New tickets in the last 7 days; quiet days show 0." empty={none}>
          <Box height={220}>
            <BarChart data={days} margin={{ top: 16, right: 12, bottom: 4, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="label" interval={0} height={40} label={{ value: "Day (month-day)", position: "insideBottom", offset: 0 }} />
              <YAxis allowDecimals={false} width={44} label={{ value: "Tickets", angle: -90, position: "insideLeft" }} />
              <Tooltip />
              <Bar dataKey="count" name="Tickets" fill={BAR} />
            </BarChart>
          </Box>
        </Card>
        {o.photo_checks && <PhotoTile p={o.photo_checks} />}
      </div>
    </div>
  );
}
