/** Page title, one-line explanation and optional actions (shared by every page). */
export function PageHeader({ title, subtitle, children }) {
  return (
    <div className="page-head">
      <div>
        <h2>{title}</h2>
        {subtitle && <p className="subtitle">{subtitle}</p>}
      </div>
      {children && <div className="page-actions">{children}</div>}
    </div>
  );
}

/** Small coloured label. The text always carries the meaning; colour only reinforces it. */
export function Badge({ kind = "", children }) {
  return <span className={`badge ${kind}`}>{children}</span>;
}

export const LABELS = { new: "New", triaged: "Analysed", drafted: "Draft ready", waiting_customer: "Waiting on customer", resolved: "Resolved" };
export const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
