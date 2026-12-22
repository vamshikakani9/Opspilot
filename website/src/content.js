// The help articles: markdown files in website/content/help, the one source for this site and for the support team's automatic replies.

export const TOPICS = ["Getting started", "Using Lumo AI", "Orders & shipping", "Billing & plans", "Account & privacy"];

const files = import.meta.glob("../content/help/*.md", { query: "?raw", import: "default", eager: true });

/** Splits one article file into its header fields and body; the slug is the file name without .md. */
export function parseArticle(slug, raw) {
  const text = raw.replace(/\r\n/g, "\n");
  const end = text.indexOf("\n---\n", 4);
  const meta = {};
  for (const line of text.slice(4, end).split("\n")) {
    const i = line.indexOf(":");
    if (i > 0) meta[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  const body = text.slice(end + 5).trim();
  return { slug, title: meta.title, topic: meta.topic, order: Number(meta.order) || 99, minutes: Number(meta.minutes) || 2, summary: meta.summary || "", body };
}

export const ARTICLES = Object.entries(files)
  .map(([path, raw]) => parseArticle(path.split("/").pop().replace(/\.md$/, ""), raw))
  .sort((a, b) => a.order - b.order);

/** Returns the article with this slug, or undefined. */
export function findArticle(slug) {
  return ARTICLES.find((a) => a.slug === slug);
}

/** Returns the articles in one topic, in order. */
export function articlesIn(topic) {
  return ARTICLES.filter((a) => a.topic === topic);
}

/** Returns the best matching article for a typed question, or undefined when no word matches. Title words count three times. */
export function bestMatch(query) {
  const words = [...new Set(query.toLowerCase().match(/[a-z0-9]+/g) || [])].filter((w) => w.length > 2 && !STOP.has(w));
  let best;
  let top = 0;
  for (const a of ARTICLES) {
    const title = a.title.toLowerCase();
    const text = `${a.summary} ${a.body}`.toLowerCase();
    const score = words.reduce((n, w) => n + (title.includes(w) ? 3 : 0) + (text.includes(w) ? 1 : 0), 0);
    if (score > top) {
      top = score;
      best = a;
    }
  }
  return best;
}

/** Returns up to `limit` articles matching the typed words, best first; nothing under 3 characters. Local keyword search, no AI. Title words count three times. */
export function suggest(query, limit = 3) {
  if (query.trim().length < 3) return [];
  const words = [...new Set(query.toLowerCase().match(/[a-z0-9]+/g) || [])].filter((w) => w.length > 2 && !STOP.has(w));
  return ARTICLES.map((a) => {
    const title = a.title.toLowerCase();
    const text = `${a.summary} ${a.body}`.toLowerCase();
    return { a, score: words.reduce((n, w) => n + (title.includes(w) ? 3 : 0) + (text.includes(w) ? 1 : 0), 0) };
  }).filter((x) => x.score > 0).sort((x, y) => y.score - x.score).slice(0, limit).map((x) => x.a);
}

const STOP = new Set(["the", "and", "for", "are", "can", "how", "what", "does", "with", "this", "that", "from", "about", "have", "will", "your", "you", "which", "when"]);
