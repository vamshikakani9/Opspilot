import { Link } from "react-router-dom";
import { articlesIn, TOPICS } from "../content.js";
import Shell from "../Shell.jsx";

/** The help centre: every topic with its guides, and a way to raise a ticket. */
export default function HelpCentre() {
  return (
    <Shell theme="light">
      <main className="wrap">
        <h1 className="h-page">Help <span className="ser">centre</span></h1>
        <p className="art-lead">Quick answers come straight from our guides, and common requests are handled straight away. Anything else, including payments and refunds, goes to our team.</p>
        <div className="topic-grid">
          {TOPICS.map((t) => {
            const items = articlesIn(t);
            return items.length ? (
              <section key={t} className="topic-card" aria-labelledby={`t-${t}`}>
                <h2 id={`t-${t}`}>{t}</h2>
                <ul>{items.map((a) => <li key={a.slug}><Link to={`/help/${a.slug}`}>{a.title}</Link></li>)}</ul>
              </section>
            ) : null;
          })}
        </div>
        <div className="cta-dark">
          <div><h2>Still need help?</h2><p>Raise a ticket. Common requests such as order status, password, plan changes, address and invoices are handled straight away, and anything else goes to our team.</p></div>
          <Link to="/tickets/new" className="pill p-lime">Raise a ticket</Link>
        </div>
      </main>
    </Shell>
  );
}
