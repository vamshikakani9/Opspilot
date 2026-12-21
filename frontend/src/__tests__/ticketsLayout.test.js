import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8");
const main = readFileSync(join(process.cwd(), "src", "main.jsx"), "utf8");
const rule = (selector) => css.match(new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\{([^}]*)\\}`))?.[1] || "";

describe("Tickets list layout", () => {
  // jsdom has no layout, so these guard the CSS choices that keep the table inside 1280px and readable at 1920px.
  it("uses a fixed table layout with column widths that add up to 100%", () => {
    expect(rule(".tk-table")).toContain("table-layout: fixed");
    const widths = [...css.matchAll(/\.tk-table \.c-\w+ \{ width: (\d+)%/g)].map((m) => Number(m[1]));
    expect(widths).toHaveLength(6);
    expect(widths.reduce((a, b) => a + b, 0)).toBe(100);
  });

  it("sets no minimum table width, so the table never needs a horizontal scroll at 1280px", () => {
    expect(rule(".tk-table")).not.toMatch(/min-width/);
    expect(rule(".tk-table-wrap")).not.toMatch(/min-width/);
  });

  it("caps the page at 1440px for this page only", () => {
    expect(rule("main.tk-page")).toContain("max-width: 1440px");
    expect(rule("main")).toContain("max-width: 1180px");
  });

  it("keeps Assignee and Category in one non-wrapping row", () => {
    expect(rule(".tk-selects")).toContain("flex-wrap: nowrap");
  });

  it("loads the shared tokens before the rules that use them", () => {
    expect(main.indexOf('import "./tokens.css"')).toBeGreaterThan(-1);
    expect(main.indexOf('import "./tokens.css"')).toBeLessThan(main.indexOf('import "./styles.css"'));
  });

  it("turns off animation for people who ask for reduced motion", () => {
    expect(css).toMatch(/prefers-reduced-motion: reduce\) \{ \.tk-page/);
  });
});
