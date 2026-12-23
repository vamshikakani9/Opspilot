import { useState } from "react";
import { day } from "./Orders.jsx";
import { when } from "./MyTickets.jsx";

/** The words for a choice, shown before the customer confirms it. */
function consequence(choice, plan) {
  if (choice === "pause") return "Your plan will be paused for 30 days. You can undo this for 24 hours.";
  const end = plan && plan.renews_at ? ` on ${day(plan.renews_at)}` : " at the end of the current period";
  return `Your plan will end${end}. You keep Lumo AI Pro until then. You can undo this for 24 hours.`;
}

/** Pause and cancel buttons with a confirm step: choosing one shows what will happen and asks again; nothing is sent until "Yes".
 *  The highlighted button is only a suggestion. `onDecline` adds a "Not now" button (used on a ticket offer). */
export function PlanChoice({ plan, highlight, busy, onConfirm, onDecline }) {
  const [choice, setChoice] = useState(null);
  const label = { pause: "Pause for one month", cancel: "Cancel at end of period" };
  return (
    <div>
      <div className="confirm-row">
        {["pause", "cancel"].map((c) => (
          <button key={c} type="button" className={`pill ${highlight === c ? "p-lime" : "p-ink"}`} disabled={busy} onClick={() => setChoice(c)}>{label[c]}</button>
        ))}
        {onDecline && <button type="button" className="pill p-ink" disabled={busy} onClick={onDecline}>Not now</button>}
      </div>
      {choice && (
        <div role="alertdialog" aria-label="Confirm your choice" className="confirm-card">
          <p><strong>{label[choice]}?</strong> {consequence(choice, plan)}</p>
          <div className="confirm-row">
            <button type="button" className="pill p-lime" disabled={busy} onClick={() => onConfirm(choice)}>{choice === "pause" ? "Yes, pause my plan" : "Yes, cancel my plan"}</button>
            <button type="button" className="pill p-ink" disabled={busy} onClick={() => setChoice(null)}>Keep my plan as it is</button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Says what the change did and offers Undo while the 24 hours last. */
export function UndoNote({ action, plan, busy, onUndo }) {
  const done = action.choice === "pause" ? `Your plan is paused${plan && plan.paused_until ? ` until ${day(plan.paused_until)}` : ""}.`
    : `Your plan will end${plan && plan.renews_at ? ` on ${day(plan.renews_at)}` : " at the end of the current period"}.`;
  return (
    <p role="status" className="ok">
      {done} {action.undo_until && <>You can undo this until {when(action.undo_until)}. <button type="button" className="linklike" disabled={busy} onClick={onUndo}>Undo</button></>}
    </p>
  );
}
