import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const read = (f) => readFileSync(join(process.cwd(), "src", f), "utf8");
const tokens = read("tokens.css");
const styles = read("styles.css");
const vars = Object.fromEntries([...tokens.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
const value = (v) => (v.startsWith("--") ? vars[v] : v);

/** Gives the WCAG relative luminance of a #rrggbb colour. */
function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
/** Gives the WCAG contrast ratio between two #rrggbb colours. */
function ratio(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe("design tokens", () => {
  it("keeps the original palette values exactly, so no other page changes", () => {
    expect(vars).toMatchObject({
      "--bg": "#eef0f7", "--card": "#fff", "--line": "#e2e4ec", "--ink": "#111827", "--muted": "#4b5563",
      "--accent": "#5b3df5", "--accent-soft": "#efebff", "--accent-dark": "#4527d6", "--warn": "#9a3412", "--good": "#166534", "--bad": "#b42318",
    });
  });

  it("defines each variable once: the palette lives only in tokens.css", () => {
    expect(styles).not.toMatch(/--(bg|card|line|ink|muted|accent|accent-soft|accent-dark|warn|good|bad)\s*:/);
  });

  const CHIPS = ["neutral", "urgent", "high", "medium", "low", "analysed", "draft", "needs", "ai", "waiting"];
  it.each(CHIPS)("chip %s text on its fill is at least 4.5:1", (name) => {
    expect(ratio(value(`--chip-${name}-fg`).replace(/^#fff$/, "#ffffff"), value(`--chip-${name}-bg`))).toBeGreaterThanOrEqual(4.5);
  });

  const PAIRS = [
    ["ink on card", "--ink", "--card"], ["muted on card", "--muted", "--card"], ["muted on page", "--muted", "--bg"],
    ["muted on table head", "--muted", "--surface-head"], ["muted on row hover", "--muted", "--surface-row-hover"],
    ["accent-dark on page (greeting)", "--accent-dark", "--bg"], ["accent-dark on soft accent (next step, selected)", "--accent-dark", "--accent-soft"],
    ["accent-dark on card (next step)", "--accent-dark", "--card"], ["white on accent (primary button)", "#ffffff", "--accent"],
    ["white on accent-dark (primary hover)", "#ffffff", "--accent-dark"], ["bad on card", "--bad", "--card"], ["warn on card", "--warn", "--card"],
    ["good on card", "--good", "--card"], ["segmented text on track", "#374151", "--surface-track"], ["segmented text on card", "#374151", "--card"],
    ["error text on error panel", "--bad", "#fff5f4"], ["muted on error panel", "--muted", "#fff5f4"],
  ];
  it.each(PAIRS)("%s is at least 4.5:1", (_name, fg, bg) => {
    const norm = (v) => (value(v) === "#fff" ? "#ffffff" : value(v));
    expect(ratio(norm(fg), norm(bg))).toBeGreaterThanOrEqual(4.5);
  });
});

describe("status chips", () => {
  const purples = ["--accent", "--accent-dark", "--accent-soft"].map((v) => vars[v]);
  it.each(["neutral", "analysed", "draft", "low", "ai", "waiting"])("the %s chip does not reuse the action purple", (name) => {
    expect(purples).not.toContain(vars[`--chip-${name}-bg`]);
    expect(purples).not.toContain(vars[`--chip-${name}-fg`]);
  });
  it("gives New, Analysed, Draft ready, Resolved, Answered by AI and Waiting on customer six different fills", () => {
    const fills = ["neutral", "analysed", "draft", "low", "ai", "waiting"].map((n) => vars[`--chip-${n}-bg`]);
    expect(new Set(fills).size).toBe(6);
  });
});
