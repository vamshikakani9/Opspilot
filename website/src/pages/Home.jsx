import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { bestMatch, findArticle } from "../content.js";
import { PRODUCT } from "../content/product.js";
import Shell from "../Shell.jsx";
import { BatteryArt, HeroVisual, LandmarkArt, useWordByWord } from "../visuals.jsx";

const LANGS = {
  es: { label: "Spanish", heard: "¿Dónde puedo comprar billetes de tren?", said: "Where can I buy train tickets?" },
  ja: { label: "Japanese", heard: "博物館は十時に開きます。", said: "The museum opens at ten." },
  fr: { label: "French", heard: "La boulangerie est juste à gauche.", said: "The bakery is just on the left." },
  hi: { label: "Hindi", heard: "स्टेशन यहाँ से पाँच मिनट दूर है।", said: "The station is five minutes from here." },
};
const CHIPS = [
  ["pair-lumo-with-your-phone", "Pair with my phone"],
  ["supported-languages", "Which languages?"],
  ["delivery-times-and-tracking", "Delivery times"],
  ["privacy-and-the-camera-light", "Camera and privacy"],
];
const STEPS = [
  ["01", "Pair once", "Open the Lumo app, hold the glasses near your phone, done."],
  ["02", 'Say "Hey Lumo"', "Ask a question, start translation, or ask about what you see."],
  ["03", "Hear the answer", "Open-ear speakers answer quietly. People nearby barely hear it."],
];
const MARQUEE = ["Order ramen in Tokyo", "Read a street sign in Lisbon", "Ask what that bird is", "Reply to a message, hands-free", "Remember a name"];

/** The "Ask Lumo support" box: question chips and a search field answered from the help articles, with a Raise a ticket button. */
function AskSupport() {
  const [slug, setSlug] = useState(CHIPS[0][0]);
  const [typed, setTyped] = useState("");
  const [missed, setMissed] = useState(false);
  const article = missed ? null : findArticle(slug);

  /** Looks up the typed question in the help articles; no match shows the raise-a-ticket hint. */
  function ask(e) {
    e.preventDefault();
    const hit = bestMatch(typed);
    setMissed(!hit);
    if (hit) setSlug(hit.slug);
  }

  return (
    <div className="ask-card">
      <form onSubmit={ask} role="search">
        <label htmlFor="f-ask" className="ask-label">What do you need help with?</label>
        <div className="ask-row">
          <input id="f-ask" type="search" placeholder="Type a question, or pick one below" value={typed} onChange={(e) => setTyped(e.target.value)} />
          <button type="submit" className="pill p-ink">Ask</button>
        </div>
      </form>
      <div className="chips">
        {CHIPS.map(([s, label]) => (
          <button key={s} type="button" className="chip q" aria-pressed={!missed && slug === s} onClick={() => { setMissed(false); setSlug(s); }}>{label}</button>
        ))}
      </div>
      <div className="ask-answer" aria-live="polite">
        <p className="eyebrow">From the help centre</p>
        {article ? (
          <>
            <p className="ask-title">{article.title}</p>
            <p className="ask-body">{article.summary}</p>
            <Link to={`/help/${article.slug}`} className="link-ink">Read the full guide →</Link>
          </>
        ) : (
          <p className="ask-body">We couldn't find a guide for that. Raise a ticket and we'll point you to the right place.</p>
        )}
      </div>
      <div className="ask-foot">
        <span>Didn't answer your question?</span>
        <Link to="/tickets/new" className="pill p-ink">Raise a ticket</Link>
      </div>
    </div>
  );
}

/** The home page: hero with the language preview, feature grid, how it works, plans and Ask Lumo support. */
export default function Home() {
  const [lang, setLang] = useState("es");
  const [period, setPeriod] = useState("month");
  const { hash } = useLocation();
  const cur = LANGS[lang];
  const said = useWordByWord(`"${cur.said}"`);

  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);

  return (
    <Shell theme="dark" footer="big">
      <main>
        <section className="hero wrap">
          <div className="hero-top">
            <h1 className="h-hero">AI you <span className="ser accent">wear.</span></h1>
            <div className="hero-side">
              <p>Lumo glasses translate conversations as they happen, tell you about what you are looking at, and answer quietly in your ear.</p>
              <div className="row"><Link className="pill p-lime" to="/#plans">Pre-order · {PRODUCT.glassesPrice}</Link><a className="pill p-ghost" href="#how">Watch the film</a></div>
            </div>
          </div>
          <div className="hero-photo">
            <HeroVisual />
            <div className="hero-overlay">
              <div className="glass-card">
                <p className="gc-top"><span className="dot" />Live translation · heard in {cur.label}</p>
                <p className="gc-heard">{cur.heard}</p>
                <p className="gc-said" aria-label={`"${cur.said}"`}><span aria-hidden="true">{said}</span></p>
              </div>
              <div role="group" aria-label="Choose a language to preview" className="langs">
                {Object.entries(LANGS).map(([k, l]) => (
                  <button key={k} type="button" className="chip" aria-pressed={lang === k} onClick={() => setLang(k)}>{l.label}</button>
                ))}
              </div>
            </div>
          </div>
        </section>

        <div className="marquee" aria-hidden="true">
          <div className="mq">{[0, 1].map((n) => MARQUEE.map((t) => <span key={`${n}${t}`}>{t}<i>✦</i></span>))}</div>
        </div>

        <section id="glasses" className="cream-band">
          <div className="wrap band">
            <div className="band-head">
              <h2 className="h-sec">One pair. <span className="ser">Every</span> moment.</h2>
              <p>Translation, vision and voice in a frame that weighs about the same as your sunglasses.</p>
            </div>
            <div className="bento">
              <div className="b-translate">
                <p className="eyebrow lime">Translate</p>
                <div className="bubbles">
                  <div className="bub-l">Il treno per Firenze parte dal binario sei.</div>
                  <div className="bub-r">The train to Florence leaves from platform six.</div>
                </div>
                <h3>Talk to anyone. <span className="ser">Keep eye contact.</span></h3>
              </div>
              <div className="b-photo">
                <LandmarkArt />
                <div className="b-quote"><p className="eyebrow">Ask what you see</p><p>"That's the Duomo. Its dome was finished in 1436."</p></div>
              </div>
              <div className="b-private">
                <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#07080B" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="4" y="10" width="16" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></svg>
                <div><h3>Private by design</h3><p>A light shows when the camera is on. Nothing is saved unless you choose.</p></div>
              </div>
              <div className="b-battery">
                <BatteryArt />
                <p className="big-num">{PRODUCT.batteryHours}<span> h</span></p>
                <div><h3>All-day battery</h3><p>Plus a pocket case that charges on the go.</p></div>
              </div>
            </div>
          </div>
        </section>

        <section id="how" className="wrap dark-sec">
          <h2 className="h-sec">Glasses on. <span className="ser accent">That's it.</span></h2>
          <div className="steps3">
            {STEPS.map(([n, t, d]) => <div key={n}><span className="n">{n}</span><h3>{t}</h3><p>{d}</p></div>)}
          </div>
        </section>

        <section id="plans" className="wrap plans">
          <div className="plans-head">
            <h2>Pick your Lumo</h2>
            <div role="group" aria-label="Billing period for AI Pro" className="langs period">
              {[["month", "Monthly"], ["year", "Yearly"]].map(([k, l]) => <button key={k} type="button" className="chip light-chip" aria-pressed={period === k} onClick={() => setPeriod(k)}>{l}</button>)}
            </div>
          </div>
          <div className="plan-grid">
            <div className="plan dark-plan">
              <h3>Lumo Glasses</h3>
              <p className="price">{PRODUCT.glassesPrice}</p>
              <p className="plan-d">Everyday translation and visual answers with a daily allowance, voice help, messages. Clear or prescription lenses.</p>
              <a className="pill p-ghost self-start" href="#plans">Choose glasses</a>
            </div>
            <div className="plan cream-plan">
              <div className="plan-title"><h3>Glasses + Lumo AI Pro</h3><span className="badge">Unlimited AI</span></div>
              <p className="price">{PRODUCT.glassesPrice} <span>+ {period === "month" ? `${PRODUCT.proMonthly}/month` : `${PRODUCT.proYearly}/year`}</span></p>
              <p className="plan-d">Unlimited translation and visual answers, conversation summaries, priority help. Cancel any time.</p>
              <a className="pill p-ink self-start" href="#plans">Choose Pro</a>
            </div>
          </div>
        </section>

        <section id="support" className="cream-band">
          <div className="wrap ask-band">
            <div className="ask-intro">
              <h2 className="h-sec">Ask Lumo <span className="ser">support.</span></h2>
              <p>Quick answers come straight from our help guides, and common requests such as order status, password, plan, address and invoices are handled straight away. Anything else, including payments and refunds, goes to our team.</p>
              <Link to="/help" className="link-ink">Browse the help centre →</Link>
            </div>
            <AskSupport />
          </div>
        </section>
      </main>

      <footer className="foot-big">
        <nav aria-label="Footer" className="foot-links">
          <Link to="/#glasses">Glasses</Link><Link to="/#plans">AI Pro</Link><Link to="/help">Help centre</Link>
          <Link to="/orders">Track order</Link><Link to="/help/privacy-and-the-camera-light">Privacy</Link>
        </nav>
        <p className="foot-word" aria-hidden="true">lumo<span>.</span></p>
        <p className="foot-note">© 2026 Lumo, a fictional demo brand.</p>
      </footer>
    </Shell>
  );
}
