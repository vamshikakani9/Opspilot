import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";
import { day } from "./Orders.jsx";
import { InvoiceSend } from "./InvoiceSend.jsx";
import { PlanChoice, UndoNote } from "./PlanChoice.jsx";

const PLAN_STATUS = { active: "Active", paused: "Paused", cancelling: "Ends at the end of the period", cancelled: "Cancelled" };

/** The Account page: the customer's Lumo AI Pro plan (which they can pause or cancel here, with a confirm step and 24 hours to undo) and their invoices. */
export default function Account() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState("");
  const load = () => api.account().then(setData).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  /** Runs one plan action, then shows the fresh account or the server's reason. */
  async function run(call) {
    setBusy(true);
    setError("");
    setSent("");
    try { const r = await call(); if (r && r.message) setSent(r.message); await load(); return true; } catch (e) { setError(e.message); return false; } finally { setBusy(false); }
  }
  const plan = data && data.plan;
  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Your <span className="ser">account</span></h1>
        {error && <p role="alert" className="err">{error}</p>}
        {sent && <p role="status" className="ok">{sent}</p>}
        {!data && !error && <p role="status">Loading…</p>}
        {data && (
          <>
            <section className="card" aria-label="Your plan">
              <h2 className="h-card">Lumo AI Pro</h2>
              {plan ? (
                <>
                  <p><strong>{plan.plan_label}</strong> · {PLAN_STATUS[plan.status] || plan.status}</p>
                  {plan.status === "paused" && plan.paused_until && <p className="hint">Paused until {day(plan.paused_until)}.</p>}
                  {plan.status !== "paused" && plan.status !== "cancelled" && plan.renews_at && <p className="hint">{plan.status === "cancelling" ? "Ends" : "Renews"} on {day(plan.renews_at)}.</p>}
                  {data.can_change && <PlanChoice plan={plan} busy={busy} onConfirm={(c) => run(() => api.changePlan(c))} />}
                  {data.plan_action && <UndoNote action={data.plan_action} plan={plan} busy={busy} onUndo={() => run(() => api.undoAction(data.plan_action.id))} />}
                </>
              ) : <p className="hint">You don't have Lumo AI Pro. <Link to="/#plans">See the plans.</Link></p>}
            </section>
            <section className="card" aria-label="Your invoices">
              <h2 className="h-card">Invoices</h2>
              {data.invoices.length === 0 ? <p className="hint">No invoices yet.</p> : (
                <ul className="invoices">
                  {data.invoices.map((i) => (
                    <li key={i.invoice_number}>
                      <span className="inv-no">{i.invoice_number}</span>
                      <span className="inv-d">{i.description}{i.order_number ? ` · ${i.order_number}` : ""}</span>
                      <span className="inv-a">${i.amount.toFixed(2)}</span>
                      <time dateTime={i.issued_at}>{day(i.issued_at)}</time>
                      {data.email_hint && <InvoiceSend number={i.invoice_number} emailHint={data.email_hint} busy={busy} onConfirm={() => run(() => api.sendInvoice(i.invoice_number))} />}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </main>
    </Shell>
  );
}
