import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ARTICLES, articlesIn, findArticle, TOPICS } from "../content.js";
import { ArticleBody } from "../markdown.jsx";
import { PRODUCT } from "../content/product.js";
import Shell from "../Shell.jsx";

/** One help article: breadcrumbs, topic sidebar, the guide, a helpful yes/no, the raise-a-ticket box and related guides. */
export default function HelpArticle() {
  const { slug } = useParams();
  const a = findArticle(slug);
  const [fb, setFb] = useState(null);
  if (!a) {
    return (
      <Shell theme="light">
        <main className="wrap narrow"><h1 className="h-page">Guide not found</h1><p className="art-lead">Try the <Link to="/help">help centre</Link>.</p></main>
      </Shell>
    );
  }
  const related = ARTICLES.filter((x) => x.slug !== a.slug && x.topic === a.topic).concat(ARTICLES.filter((x) => x.topic !== a.topic)).slice(0, 3);
  return (
    <Shell theme="light">
      <main className="wrap">
        <nav aria-label="Breadcrumb">
          <ol className="crumbs">
            <li><Link to="/help">Help centre</Link></li><li aria-hidden="true">/</li>
            <li>{a.topic}</li><li aria-hidden="true">/</li>
            <li aria-current="page"><strong>{a.title}</strong></li>
          </ol>
        </nav>
        <div className="art-layout">
          <aside className="side" aria-label="Help topics">
            <p className="side-h">Topics</p>
            {TOPICS.map((t) => {
              const first = articlesIn(t)[0];
              return first ? <Link key={t} to={`/help/${first.slug}`} aria-current={t === a.topic ? "page" : undefined}>{t}</Link> : null;
            })}
          </aside>
          <article className="art">
            <header>
              <h1 className="h-art">{a.title}</h1>
              <p className="art-meta">{a.topic} · {a.minutes} min read · Updated {PRODUCT.updated}</p>
            </header>
            <ArticleBody body={a.body} />
            <div className="fb-row">
              <span>{fb === null ? "Was this guide helpful?" : fb === "yes" ? "Thanks, glad it helped." : "Sorry about that. Raise a ticket below and our team will help."}</span>
              {fb === null && (
                <span className="fb-btns">
                  <button type="button" className="fb" onClick={() => setFb("yes")}>Yes</button>
                  <button type="button" className="fb" onClick={() => setFb("no")}>No</button>
                </span>
              )}
            </div>
            <div className="cta-dark">
              <div><h2>Still need help?</h2><p>Raise a ticket. Common requests such as order status, password, plan changes, address and invoices are handled straight away, and anything else goes to our team.</p></div>
              <Link to="/tickets/new" className="pill p-lime">Raise a ticket</Link>
            </div>
            <section aria-labelledby="rel">
              <h2 id="rel" className="rel-h">Related guides</h2>
              <div className="rel-grid">
                {related.map((r) => <Link key={r.slug} to={`/help/${r.slug}`} className="rel-card"><strong>{r.title}</strong><span>{r.topic}</span></Link>)}
              </div>
            </section>
          </article>
        </div>
      </main>
    </Shell>
  );
}
