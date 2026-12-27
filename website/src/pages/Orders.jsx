import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import Shell from "../Shell.jsx";
import { AddressForm, AddressUndo } from "./AddressForm.jsx";

/** The words a customer sees for an order status, and how far along the five steps it is (0 = not started). */
export const ORDER_STATUS = {
  placed: ["Order placed", 1], packed: ["Packed", 2], shipped: ["Shipped", 3], out_for_delivery: ["Out for delivery", 4], delivered: ["Delivered", 5],
  delayed: ["Delayed", 3], lost: ["Lost in transit", 3], returned: ["Returned", 0],
};
const STEPS = ["Placed", "Packed", "Shipped", "Out for delivery", "Delivered"];

/** Formats a date (or time) for the customer, such as "5 Jan 2027"; empty text when there is none. */
export function day(iso) {
  return iso ? new Date(iso).toLocaleDateString([], { dateStyle: "medium" }) : "";
}

/** One order card: number, items, status word, a five-step progress line and the carrier, tracking number and expected date.
 *  An order that has not shipped also offers "Change delivery address" (password and confirm step, undo for 24 hours). */
function OrderCard({ o, onChanged }) {
  const [label, step] = ORDER_STATUS[o.status] || [o.status, 0];
  const late = o.status === "delayed" || o.status === "lost";
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(call, close) {
    setBusy(true);
    setError("");
    try { await call(); if (close) setOpen(false); await onChanged(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return (
    <li className="order">
      <div className="order-head">
        <div><p className="order-no">{o.order_number}</p><p className="order-items">{o.items}</p></div>
        <span className={`t-status ${late ? "closed" : o.status === "delivered" ? "s4" : "s3"}`}>{label}</span>
      </div>
      <ol className="steps5" aria-label={`Progress for ${o.order_number}`}>
        {STEPS.map((s, i) => <li key={s} className={i < step ? "done" : ""}>{s}</li>)}
      </ol>
      <dl className="order-facts">
        {o.carrier && <div><dt>Carrier</dt><dd>{o.carrier}</dd></div>}
        {o.tracking_number && <div><dt>Tracking number</dt><dd>{o.tracking_number}</dd></div>}
        {o.status === "delivered" && o.delivered_at ? <div><dt>Delivered</dt><dd>{day(o.delivered_at)}</dd></div>
          : o.estimated_delivery && <div><dt>{late ? "Was expected" : "Expected"}</dt><dd>{day(o.estimated_delivery)}</dd></div>}
        {o.status === "delivered" && o.warranty_until && <div><dt>Warranty until</dt><dd>{day(`${o.warranty_until}T12:00:00`)}</dd></div>}
      </dl>
      {o.address_undo && <AddressUndo order={o.order_number} undoUntil={o.address_undo.undo_until} busy={busy} onUndo={() => run(() => api.undoAddress(o.address_undo.id))} />}
      {o.can_change_address && !open && <button type="button" className="pill p-ink" onClick={() => setOpen(true)}>Change delivery address</button>}
      {open && <AddressForm order={o.order_number} busy={busy} onCancel={() => setOpen(false)} onSubmit={(v) => run(() => api.changeAddress(o.order_number, v), true)} />}
      {error && <p role="alert" className="err">{error}</p>}
      {late && <p className="hint">This order is taking longer than planned. <Link to="/tickets/new">Raise a ticket</Link> and a person will look into it.</p>}
    </li>
  );
}

/** The Track order page: the signed-in customer's orders with their status, carrier, tracking number and expected delivery. */
export default function Orders() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const load = () => api.orders().then(setRows).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);
  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Track your <span className="ser">order</span></h1>
        {error && <p role="alert" className="err">{error}</p>}
        {rows === null && !error && <p role="status">Loading…</p>}
        {rows && rows.length === 0 && <p className="art-lead">You haven't placed an order yet.</p>}
        {rows && rows.length > 0 && <ul className="orders">{rows.map((o) => <OrderCard key={o.order_number} o={o} onChanged={load} />)}</ul>}
        <p className="aside">Something wrong with an order? <Link to="/tickets/new">Raise a ticket</Link>.</p>
      </main>
    </Shell>
  );
}
