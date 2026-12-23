import { useState } from "react";
import { when } from "./MyTickets.jsx";

const EMPTY = { line1: "", line2: "", city: "", postcode: "", country: "", password: "" };

/** The delivery address form with a confirm step. The typed address and password go only to `onSubmit` and are never kept or shown again;
 *  the form always starts empty because no address is ever sent back to the page. */
export function AddressForm({ order, busy, onSubmit, onCancel }) {
  const [v, setV] = useState(EMPTY);
  const [review, setReview] = useState(false);
  const set = (k) => (e) => setV({ ...v, [k]: e.target.value });
  const ready = v.line1.trim() && v.city.trim() && v.postcode.trim() && v.country.trim() && v.password;
  return (
    <form className="form" aria-label={`Change delivery address for ${order}`} onSubmit={(e) => { e.preventDefault(); if (ready) setReview(true); }}>
      <label htmlFor={`a1-${order}`}>Address line 1</label>
      <input id={`a1-${order}`} value={v.line1} onChange={set("line1")} maxLength={100} autoComplete="off" />
      <label htmlFor={`a2-${order}`}>Address line 2 <span className="opt">(optional)</span></label>
      <input id={`a2-${order}`} value={v.line2} onChange={set("line2")} maxLength={100} autoComplete="off" />
      <label htmlFor={`ac-${order}`}>City</label>
      <input id={`ac-${order}`} value={v.city} onChange={set("city")} maxLength={60} autoComplete="off" />
      <label htmlFor={`ap-${order}`}>Postcode</label>
      <input id={`ap-${order}`} value={v.postcode} onChange={set("postcode")} maxLength={20} autoComplete="off" />
      <label htmlFor={`an-${order}`}>Country</label>
      <input id={`an-${order}`} value={v.country} onChange={set("country")} maxLength={60} autoComplete="off" />
      <label htmlFor={`aw-${order}`}>Your password <span className="opt">(to confirm it is you)</span></label>
      <input id={`aw-${order}`} type="password" value={v.password} onChange={set("password")} maxLength={128} autoComplete="current-password" />
      {!review && (
        <div className="confirm-row">
          <button type="submit" className="pill p-lime" disabled={busy || !ready}>Review the change</button>
          <button type="button" className="pill p-ink" disabled={busy} onClick={onCancel}>Cancel</button>
        </div>
      )}
      {review && (
        <div role="alertdialog" aria-label="Confirm the new address" className="confirm-card">
          <p><strong>Change the delivery address of {order}?</strong> The order will go to the address you typed. You can undo this for 24 hours while the order has not shipped.</p>
          <div className="confirm-row">
            <button type="button" className="pill p-lime" disabled={busy} onClick={() => onSubmit(v)}>Yes, change my address</button>
            <button type="button" className="pill p-ink" disabled={busy} onClick={() => setReview(false)}>Keep my current address</button>
          </div>
        </div>
      )}
    </form>
  );
}

/** Says the address was changed and offers Undo while the 24 hours last (the address itself is never shown). */
export function AddressUndo({ order, undoUntil, busy, onUndo }) {
  return (
    <p role="status" className="ok">
      The delivery address of {order} was changed. {undoUntil && <>You can undo this until {when(undoUntil)}. <button type="button" className="linklike" disabled={busy} onClick={onUndo}>Undo</button></>}
    </p>
  );
}
