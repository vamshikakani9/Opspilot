import { useState } from "react";
import { api } from "../api.js";
import { PageHeader } from "../components.jsx";
import AnalyticsOverview from "./AnalyticsOverview.jsx";

/** The SQL Claude ran for an answer, so a manager can check where the numbers came from. Hidden until asked for. */
function GeneratedSql({ queries }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="sql">
      <button className="sql-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide generated SQL" : "Show generated SQL"}
      </button>
      {open && queries.map((q, i) => (
        <pre key={i} className="code">{`-- read-only query${queries.length > 1 ? ` ${i + 1}` : ""}${q.ok ? "" : " (rejected or failed)"}\n${q.sql}`}</pre>
      ))}
    </div>
  );
}

const NUMBER = /^-?\d+(\.\d+)?$/;
const MAX_BARS = 12;

/** Decides whether a query result suits a bar chart: a label column and one number column, 2 to 12 rows, no negatives.
 *  Returns the bars ({label, value}) and the column names, or null so the page shows the table alone. */
export function chartFrom(table) {
  if (!table || table.columns.length < 2 || table.rows.length < 2 || table.rows.length > MAX_BARS || table.total_rows > MAX_BARS) return null;
  const numeric = table.columns.map((_, c) => table.rows.every((r) => NUMBER.test(r[c])));
  const labelCol = 0;
  const valueCols = numeric.flatMap((n, c) => (n && c > labelCol ? [c] : []));
  if (numeric[labelCol] || valueCols.length !== 1) return null;  // two number columns are ambiguous: show the table
  const [valueCol] = valueCols;
  const bars = table.rows.map((r) => ({ label: r[labelCol], value: Number(r[valueCol]) }));
  if (bars.some((b) => b.value < 0) || bars.every((b) => b.value === 0)) return null;
  return { bars, labelName: table.columns[labelCol], valueName: table.columns[valueCol] };
}

/** A horizontal bar chart drawn with plain elements: label, bar scaled to the largest value, and the number at the right. */
function BarChart({ chart }) {
  const max = Math.max(...chart.bars.map((b) => b.value));
  const wide = Math.min(Math.max(...chart.bars.map((b) => String(b.label).length)) + 2, 34);   // room for the longest label (it wraps beyond that)
  return (
    <div className="bars" role="img" aria-label={`Bar chart of ${chart.valueName} by ${chart.labelName}: ${chart.bars.map((b) => `${b.label} ${b.value}`).join(", ")}`}>
      {chart.bars.map((b, i) => (
        <div key={i} className="bar-row" aria-hidden="true" style={{ gridTemplateColumns: `minmax(90px, ${wide}ch) 1fr 56px` }}>
          <span className="bar-label" title={b.label} style={{ whiteSpace: "normal", overflow: "visible", textOverflow: "clip", overflowWrap: "anywhere" }}>{b.label}</span>
          <span className="bar-track"><span className="bar-fill" style={{ width: `${Math.max((b.value / max) * 100, 1)}%` }} /></span>
          <span className="bar-value">{b.value}</span>
        </div>
      ))}
    </div>
  );
}

/** The rows of the last query as a table, with a note when more rows exist than are shown. */
function ResultTable({ table }) {
  return (
    <div className="result-table">
      <table>
        <thead><tr>{table.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
        <tbody>{table.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v}</td>)}</tr>)}</tbody>
      </table>
      {table.total_rows > table.rows.length && <p className="meta">Showing {table.rows.length} of {table.total_rows} rows.</p>}
    </div>
  );
}

/** The data behind an answer: a bar chart when the rows suit one (with a button for the exact figures), otherwise the table. */
function ResultView({ table }) {
  const chart = chartFrom(table);
  const [showTable, setShowTable] = useState(false);
  return (
    <div className="result">
      {chart && <BarChart chart={chart} />}
      {chart && <button className="sql-toggle" aria-expanded={showTable} onClick={() => setShowTable(!showTable)}>{showTable ? "Hide table" : "Show table"}</button>}
      {(!chart || showTable) && <ResultTable table={table} />}
    </div>
  );
}

const SUGGESTIONS = [
  "Which category has the most high-priority tickets?",
  "How many open tickets does each team member have?",
  "What share of tickets did the AI answer automatically?",
  "Which day this week had the most tickets?",
];

export default function Analytics() {
  const [q, setQ] = useState("");
  const [log, setLog] = useState([]);   // this session's questions only, newest first; nothing is stored
  const [busy, setBusy] = useState(false);
  const run = async (question) => {
    if (!question.trim() || busy) return;
    setQ(question);
    setBusy(true);
    try {
      const { answer, queries, table } = await api.ask(question);
      setLog((l) => [{ question, answer, queries: queries || [], table: table || null }, ...l]);
    } catch (err) {
      setLog((l) => [{ question, answer: `Error: ${err.message}`, failed: true }, ...l]);
    }
    setQ("");
    setBusy(false);
  };
  const submit = (e) => { e.preventDefault(); run(q); };
  return (
    <main>
      <PageHeader title="Analytics" subtitle="Ask about your support data in plain English. The AI queries the database through a read-only connection." />
      <form onSubmit={submit} className="ask">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Which category has the most urgent tickets?" />
        <button disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
      <div className="suggestions" aria-label="Suggested questions">
        {SUGGESTIONS.map((s) => <button key={s} type="button" className="chip" disabled={busy} onClick={() => run(s)}>{s}</button>)}
      </div>
      {log.map((m, i) => (
        <div key={log.length - i} className="card">
          <p className="q">{m.question}</p>
          <p className={m.failed ? "a error" : "a"}>{m.answer}</p>
          {m.table && <ResultView table={m.table} />}
          {m.queries?.length > 0 && <GeneratedSql queries={m.queries} />}
        </div>
      ))}
      <AnalyticsOverview />
    </main>
  );
}
