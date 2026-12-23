import { useState } from "react";

/** "Send me a copy" with a confirm step. It names the masked account email and says an email cannot be taken back; nothing is sent until "Yes".
 *  `onConfirm` may return a promise that resolves to false when the send failed; the box closes after any other result. */
export function InvoiceSend({ number, emailHint, busy, onConfirm, onCancel, openLabel = "Send me a copy" }) {
  const [asking, setAsking] = useState(false);
  if (!asking) return <button type="button" className="pill p-ink inv-send" disabled={busy} onClick={() => setAsking(true)}>{openLabel}</button>;
  return (
    <div role="alertdialog" aria-label={`Confirm sending ${number}`} className="confirm-card inv-confirm">
      <p><strong>Email invoice {number}?</strong> A copy goes to {emailHint}, the address on your account. An email can't be taken back once it is sent.</p>
      <div className="confirm-row">
        <button type="button" className="pill p-lime" disabled={busy} onClick={async () => { if ((await onConfirm()) !== false) setAsking(false); }}>Yes, send it</button>
        <button type="button" className="pill p-ink" disabled={busy} onClick={() => { setAsking(false); if (onCancel) onCancel(); }}>No, don't send it</button>
      </div>
    </div>
  );
}
