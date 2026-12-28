import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Badge } from "../components.jsx";

const CAUSE = { manufacturing_defect: "Looks like a manufacturing defect", accidental: "Looks accidental", wear: "Normal wear", unclear: "Unclear" };
const CAUSE_KIND = { manufacturing_defect: "p-high", accidental: "p-medium", wear: "p-low", unclear: "" };
const QUALITY = { good: "Clear photo", poor: "Poor photo", not_glasses: "Not glasses" };
const SENT = { assessment: "The customer got the assessment and was offered Create a ticket.", retry: "The customer was asked for a clearer photo.", handoff: "The customer got the plain hand-over message (no assessment shown).", none: "Nothing was sent." };

/** Shows a photo as a thumbnail that opens a larger view; Escape or a click closes it. */
function Photo({ id }) {
  const [big, setBig] = useState(false);
  useEffect(() => {
    if (!big) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setBig(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [big]);
  return (
    <>
      <button type="button" className="pa-photo" onClick={() => setBig(true)} aria-label="Enlarge the customer's photo">
        <img src={`/api/photos/${id}`} alt="Customer's photo of their glasses" />
        <span>Click to enlarge</span>
      </button>
      {big && (
        <div className="pa-lightbox" role="dialog" aria-label="Customer photo" onClick={() => setBig(false)}>
          <img src={`/api/photos/${id}`} alt="Customer's photo, enlarged" />
          <button type="button" className="pa-close" aria-label="Close photo">×</button>
        </div>
      )}
    </>
  );
}

/** Draws the confidence as a labelled bar with the percentage beside it. */
function Confidence({ value }) {
  const pct = Math.round(value * 100);
  return (
    <div className="pa-conf">
      <div className="pa-bar" role="meter" aria-label="Confidence" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}><span style={{ width: `${pct}%` }} /></div>
      <strong>{pct}%</strong>
    </div>
  );
}

/** Shows one AI assessment next to its photo, with Confirm and Override (note optional) for the assignee or lead; both only record a decision. */
function Assessment({ a, canDecide, onChanged }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const decided = a.status !== "ai";
  const usable = a.image_quality === "good";

  /** Sends the decision, then reloads the ticket so the card shows who decided. */
  async function decide(kind) {
    setBusy(true);
    setError("");
    try {
      await (kind === "confirm" ? api.confirmPhoto(a.id, note) : api.overridePhoto(a.id, note));
      setNote("");
      await onChanged();
    } catch (e) {
      setError(e.message || "Could not save the decision.");
    }
    setBusy(false);
  }

  return (
    <section className="card pa-card" aria-label="AI assessment">
      <div className="pa-head">
        <h3>AI assessment</h3>
        <Badge kind={usable ? CAUSE_KIND[a.likely_cause] : ""}>{usable ? CAUSE[a.likely_cause] : QUALITY[a.image_quality]}</Badge>
        {decided && <Badge kind={a.status === "confirmed" ? "p-low" : "p-urgent"}>{a.status === "confirmed" ? "Confirmed" : "Overridden"}</Badge>}
      </div>
      <div className="pa-body">
        <Photo id={a.photo_id} />
        <dl className="pa-facts">
          <dt>Damage</dt><dd>{a.damage_type || "Not clear"}</dd>
          <dt>Location</dt><dd>{a.location || "Not clear"}</dd>
          <dt>Likely cause</dt><dd>{CAUSE[a.likely_cause]}</dd>
          <dt>Confidence</dt><dd><Confidence value={a.confidence} /></dd>
          <dt>Photo</dt><dd>{QUALITY[a.image_quality]}</dd>
          <dt>Warranty</dt><dd>{a.warranty || "No warranty statement: a person checks it."}</dd>
          <dt>Next step</dt><dd>{a.suggested_next_step || "None suggested."}</dd>
          <dt>Reviewer</dt><dd>{a.reviewer ? `${a.reviewer.verdict === "send" ? "Approved" : "Held"}: ${a.reviewer.reason}` : "Not reviewed (no reply was written)."}</dd>
        </dl>
      </div>
      {a.visible_evidence.length > 0 && (
        <div className="pa-evidence">
          <strong>Visible evidence</strong>
          <ul>{a.visible_evidence.map((e) => <li key={e}>{e}</li>)}</ul>
        </div>
      )}
      <p className="meta">{SENT[a.reply_kind] || SENT.none}</p>
      {decided ? (
        <p className="pa-decided">{a.status === "confirmed" ? "Confirmed" : "Overridden"} by <strong>{a.decided_by}</strong>{a.decision_note ? `: “${a.decision_note}”` : "."}</p>
      ) : canDecide ? (
        <div className="pa-decide">
          <label>Note (optional)<textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} /></label>
          <div className="pa-buttons">
            <button type="button" className="ok" disabled={busy} onClick={() => decide("confirm")}>Confirm assessment</button>
            <button type="button" disabled={busy} onClick={() => decide("override")}>Override</button>
          </div>
          <p className="meta">These buttons record your decision only. They do not refund, replace or change anything.</p>
          {error && <p className="error" role="alert">{error}</p>}
        </div>
      ) : (
        <p className="meta">Only the assignee or the ops lead can confirm or override this.</p>
      )}
    </section>
  );
}

/** Lists the AI photo assessments on a ticket (nothing when the ticket has no photo). */
export default function PhotoAssessments({ t, onChanged }) {
  const list = t.photo_assessments || [];
  if (list.length === 0) return null;
  return <>{list.map((a) => <Assessment key={a.id} a={a} canDecide={Boolean(t.can_decide)} onChanged={onChanged} />)}</>;
}
