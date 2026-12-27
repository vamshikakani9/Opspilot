import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8");
const rules = [...css.matchAll(/([^{}]+)\{[^{}]*\}/g)].map((m) => m[1].trim());

describe("button hover rules", () => {
  // The generic `button:hover:not(:disabled)` has specificity (0,2,1); a primary button's own hover rule must be at least as
  // specific (it ends in `:not(:disabled)` too) or the generic grey background wins and the white text disappears.
  it.each([".portal-primary", ".login-submit", "button.ok", ".portal-ghost", ".portal-link", ".tk-tab", ".tk-load-chip", ".tk-seg-btn", ".tk-next"])("%s hover is not weaker than the generic rule", (cls) => {
    const hovers = rules.flatMap((r) => r.split(",")).map((s) => s.trim()).filter((s) => new RegExp(`^${cls.replace(".", "\\.")}(?![\\w-])`).test(s) && s.includes(":hover"));
    expect(hovers.length).toBeGreaterThan(0);
    for (const r of hovers) expect(r).toContain(":not(:disabled)");
  });

  it("disabled primary buttons use a tinted fill, not opacity over white text", () => {
    const rule = css.match(/button\.ok:disabled[^{]*\{([^}]*)\}/)[1];
    expect(rule).toContain("opacity: 1");
    expect(rule).toContain("background: #e6e1fc");
  });
});
