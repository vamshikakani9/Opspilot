// A small renderer for the help articles' markdown: headings (##), numbered steps, bullet lists, paragraphs and **bold**.

/** Turns **bold** in a line into <strong>, leaving everything else as plain text (never HTML). */
export function inline(text) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : part);
}

/** Groups the body into blocks: {type: "h2"|"steps"|"list"|"p", ...}. The first paragraph is returned separately as the lead. */
export function toBlocks(body) {
  const blocks = [];
  for (const chunk of body.split(/\n{2,}/)) {
    const lines = chunk.split("\n").filter(Boolean);
    if (!lines.length) continue;
    if (lines[0].startsWith("## ")) {
      blocks.push({ type: "h2", text: lines[0].slice(3) });
      if (lines.length > 1) blocks.push(...toBlocks(lines.slice(1).join("\n")));
    } else if (/^\d+\. /.test(lines[0])) {
      blocks.push({ type: "steps", items: lines.map((l) => l.replace(/^\d+\. /, "")) });
    } else if (lines[0].startsWith("- ")) {
      blocks.push({ type: "list", items: lines.map((l) => l.replace(/^- /, "")) });
    } else {
      blocks.push({ type: "p", text: lines.join(" ") });
    }
  }
  return blocks;
}

/** Renders an article body: the lead paragraph, numbered steps as cards, then sections and lists. */
export function ArticleBody({ body }) {
  const blocks = toBlocks(body);
  return (
    <>
      {blocks.map((b, i) => {
        if (b.type === "h2") return <h2 key={i} className="art-h2">{b.text}</h2>;
        if (b.type === "p") return <p key={i} className={i === 0 ? "art-lead" : "art-p"}>{inline(b.text)}</p>;
        if (b.type === "list") return <ul key={i} className="art-list">{b.items.map((t, j) => <li key={j}>{inline(t)}</li>)}</ul>;
        return (
          <ol key={i} className="steps">
            {b.items.map((t, j) => {
              const m = t.match(/^\*\*(.+?)\*\*\s*(.*)$/);
              return (
                <li key={j} className="step">
                  <span className="step-n" aria-hidden="true">{j + 1}</span>
                  <div>{m ? <><h3>{m[1]}</h3><p>{inline(m[2])}</p></> : <p>{inline(t)}</p>}</div>
                </li>
              );
            })}
          </ol>
        );
      })}
    </>
  );
}
