import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ARTICLES, TOPICS, bestMatch, findArticle, parseArticle } from "../content.js";

const SRC = join(__dirname, "..");
const BLOCKED = ["refund", "money back", "chargeback", "charged twice", "double charged", "cancel my subscription", "reset my password", "dispute", "fraud"];

describe("help articles", () => {
  it("has 8 to 20 articles, each with a known topic, a title and a body", () => {
    expect(ARTICLES.length).toBeGreaterThanOrEqual(8);
    expect(ARTICLES.length).toBeLessThanOrEqual(20);
    for (const a of ARTICLES) {
      expect(TOPICS).toContain(a.topic);
      expect(a.title.length).toBeGreaterThan(3);
      expect(a.body.length).toBeGreaterThan(80);
    }
  });

  it("covers every topic the brief names", () => {
    const slugs = ARTICLES.map((a) => a.slug);
    for (const s of ["pair-lumo-with-your-phone", "charging-and-battery", "start-live-translation", "supported-languages", "ask-about-what-you-see",
      "privacy-and-the-camera-light", "delivery-times-and-tracking", "returns", "manage-lumo-ai-pro", "prescription-lenses"]) expect(slugs).toContain(s);
  });

  it("answers the two demo questions in full", () => {
    const langs = findArticle("supported-languages").body;
    for (const l of ["English", "Spanish", "Japanese", "French", "Hindi"]) expect(langs).toContain(l);
    expect(findArticle("delivery-times-and-tracking").body).toContain("within 3-5 working days");
  });

  it("contains no money amounts, phone numbers, blocked-topic phrases or promises", () => {
    for (const a of ARTICLES) {
      const t = `${a.title}\n${a.body}`.toLowerCase();
      // only the prices on the product page (src/content/product.js) may appear in an article
      const prices = t.replace(/\$(349|9|90)\b/g, "");
      expect(prices, a.slug).not.toMatch(/[$£€]\s?\d|\d\s?(usd|gbp|eur)\b/);
      expect(t, a.slug).not.toMatch(/\+?\d[\d ()-]{8,}\d/);
      for (const p of BLOCKED) expect(t, `${a.slug}: ${p}`).not.toContain(p);
      expect(t, a.slug).not.toMatch(/\bwe(?:'ll| will)\b|\bguarantee/);
    }
  });

  it("matches a typed question to the right guide", () => {
    expect(bestMatch("Which languages does live translation support?").slug).toBe("supported-languages");
    expect(bestMatch("How long does delivery take?").slug).toBe("delivery-times-and-tracking");
    expect(bestMatch("how do I pair my glasses with my phone").slug).toBe("pair-lumo-with-your-phone");
    expect(bestMatch("zzz qqq")).toBeUndefined();
  });

  it("reads the header and body of an article file", () => {
    const a = parseArticle("x", "---\ntitle: T\ntopic: Getting started\norder: 3\nminutes: 4\nsummary: S\n---\nBody here.\n");
    expect(a).toMatchObject({ slug: "x", title: "T", topic: "Getting started", order: 3, minutes: 4, summary: "S", body: "Body here." });
  });
});

describe("the site shows no OpsPilot branding", () => {
  it("never mentions OpsPilot in its pages, styles, content or index.html", () => {
    const files = [];
    const walk = (d) => readdirSync(d, { withFileTypes: true }).forEach((e) => {
      const p = join(d, e.name);
      if (e.isDirectory()) { if (e.name !== "__tests__") walk(p); } else files.push(p);
    });
    walk(SRC);
    walk(join(SRC, "..", "content"));
    files.push(join(SRC, "..", "index.html"));
    for (const f of files) expect(readFileSync(f, "utf8").toLowerCase(), f).not.toContain("opspilot");
  });

  it("uses dark text on every lime button", () => {
    const css = readFileSync(join(SRC, "styles.css"), "utf8");
    expect(css).toMatch(/\.p-lime \{[^}]*color: #07080b/);
    expect(css).toMatch(/\.nav \.nav-cta[^{]*\{[^}]*color: #07080b/);
  });
});
