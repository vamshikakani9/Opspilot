import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Analytics, { chartFrom } from "../pages/Analytics.jsx";

vi.mock("../api.js", () => ({ api: { ask: vi.fn() } }));

// Builds a table in the shape the API returns.
const table = (columns, rows, total = rows.length) => ({ columns, rows, total_rows: total });
const CATEGORIES = table(["category", "n"], [["Billing", "41"], ["Technical", "29"], ["Account", "19"]]);

// Asks a question and waits for its answer card.
async function ask(response) {
  api.ask.mockResolvedValue(response);
  render(<Analytics />);
  fireEvent.change(screen.getByPlaceholderText(/e\.g\./), { target: { value: "Top categories?" } });
  fireEvent.click(screen.getByText("Ask"));
  await screen.findByText(response.answer);
}

beforeEach(() => {
  api.ask.mockReset();
});

describe("chartFrom", () => {
  it("makes bars from a label column and one number column", () => {
    // Values become numbers and the column names are kept for the description.
    expect(chartFrom(CATEGORIES)).toEqual({
      bars: [{ label: "Billing", value: 41 }, { label: "Technical", value: 29 }, { label: "Account", value: 19 }],
      labelName: "category", valueName: "n",
    });
  });

  it("finds the number column even with a text column after the label", () => {
    // Extra text columns do not stop a chart.
    expect(chartFrom(table(["category", "note", "n"], [["a", "x", "2"], ["b", "y", "3"]])).valueName).toBe("n");
  });

  it.each([
    ["no table", null],
    ["a single column", table(["subject"], [["a"], ["b"]])],
    ["one row", table(["category", "n"], [["a", "1"]])],
    ["more than 12 rows", table(["c", "n"], Array.from({ length: 13 }, (_, i) => [`c${i}`, String(i + 1)]))],
    ["a longer result cut for display", table(["c", "n"], [["a", "1"], ["b", "2"]], 40)],
    ["two number columns", table(["c", "n", "m"], [["a", "1", "2"], ["b", "3", "4"]])],
    ["no number column", table(["c", "d"], [["a", "x"], ["b", "y"]])],
    ["a number as the label", table(["year", "n"], [["2025", "1"], ["2026", "2"]])],
    ["a negative value", table(["c", "n"], [["a", "-1"], ["b", "2"]])],
    ["all zeros", table(["c", "n"], [["a", "0"], ["b", "0"]])],
    ["a blank cell in the number column", table(["c", "n"], [["a", ""], ["b", "2"]])],
  ])("gives no chart for %s", (_, t) => {
    // These shapes are shown as a table only.
    expect(chartFrom(t)).toBeNull();
  });
});

describe("Analytics page", () => {
  it("says the AI queries the database through a read-only connection, without naming Claude or MCP", () => {
    render(<Analytics />);
    expect(screen.getByText("Ask about your support data in plain English. The AI queries the database through a read-only connection.")).toBeTruthy();
    expect(screen.queryByText(/Claude|MCP/)).toBeNull();
  });

  it("shows the headline, a bar chart and the generated SQL button for a label and count result", async () => {
    // Matches the design: answer sentence, bars with values, then the SQL toggle.
    await ask({ answer: "Billing leads with 41.", queries: [{ sql: "SELECT 1", ok: true }], table: CATEGORIES });
    const chart = screen.getByRole("img");
    expect(chart.getAttribute("aria-label")).toBe("Bar chart of n by category: Billing 41, Technical 29, Account 19");
    expect(within(chart).getByText("41")).toBeTruthy();
    expect(screen.getByText("Show generated SQL")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("scales the bars to the largest value", async () => {
    // The largest value fills the track and the others are proportional.
    await ask({ answer: "Billing leads.", queries: [], table: table(["c", "n"], [["a", "40"], ["b", "10"]]) });
    const fills = [...document.querySelectorAll(".bar-fill")].map((e) => e.style.width);
    expect(fills).toEqual(["100%", "25%"]);
  });

  it("shows the exact figures as a table on request and hides them again", async () => {
    // The table is the accessible, exact view of the same rows.
    await ask({ answer: "Billing leads.", queries: [], table: CATEGORIES });
    fireEvent.click(screen.getByText("Show table"));
    const t = screen.getByRole("table");
    expect(within(t).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["category", "n"]);
    expect(within(t).getAllByRole("row")).toHaveLength(4);
    fireEvent.click(screen.getByText("Hide table"));
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows a table straight away when the rows do not suit a chart", async () => {
    // Two number columns are ambiguous, so there is no chart and no toggle.
    await ask({ answer: "Here you go.", queries: [], table: table(["c", "n", "m"], [["a", "1", "2"], ["b", "3", "4"]]) });
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.queryByText("Show table")).toBeNull();
  });

  it("says when more rows exist than are shown", async () => {
    // A 200 row result is cut for display and the page says so.
    await ask({ answer: "Many.", queries: [], table: table(["id", "x"], [["1", "a"], ["2", "b"]], 200) });
    expect(screen.getByText("Showing 2 of 200 rows.")).toBeTruthy();
  });

  it("shows only the text when there is no table", async () => {
    // A single number or a failed query leaves just the answer.
    await ask({ answer: "There are 13 tickets.", queries: [], table: null });
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows text only for an older server response without a table field", async () => {
    // The page keeps working if the API does not send table.
    await ask({ answer: "Old response.", queries: [] });
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows an error as text with no table", async () => {
    // A failed question keeps the existing error display.
    api.ask.mockRejectedValue(new Error("Claude is not configured"));
    render(<Analytics />);
    fireEvent.change(screen.getByPlaceholderText(/e\.g\./), { target: { value: "q" } });
    fireEvent.click(screen.getByText("Ask"));
    expect(await screen.findByText("Error: Claude is not configured")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
