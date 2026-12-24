import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { cloneElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Analytics, { chartFrom } from "../pages/Analytics.jsx";

vi.mock("../api.js", () => ({ api: { ask: vi.fn(), analyticsOverview: vi.fn() } }));
// jsdom has no layout, so the responsive chart wrapper is given a fixed size.
vi.mock("recharts", async (orig) => {
  const actual = await orig();
  return { ...actual, ResponsiveContainer: ({ children }) => cloneElement(children, { width: 600, height: 260 }) };
});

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
  it("does not cut off long answer-chart labels: the label column is widened and the text wraps", async () => {
    const label = "Wednesday 2026-12-23";
    await ask({ answer: "Busiest days.", queries: [], table: table(["day", "n"], [[label, "9"], ["Tuesday 2026-12-22", "4"]]) });
    const row = screen.getByText(label).closest(".bar-row");
    expect(row.style.gridTemplateColumns).toContain("22ch");
    expect(screen.getByText(label).style.whiteSpace).toBe("normal");
    expect(screen.getByText(label).style.textOverflow).toBe("clip");
  });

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

const OVERVIEW = {
  total_tickets: 20,
  categories: [{ name: "Billing", count: 10 }, { name: "Shipping", count: 6 }, { name: "Other", count: 4 }],
  handled: [{ name: "Answered by AI", count: 6 }, { name: "Self-service", count: 2 }, { name: "Handled by a person", count: 12 }],
  open_by_member: [{ name: "Anita Rao", count: 4 }, { name: "Meera Iyer", count: 2 }, { name: "Unassigned", count: 1 }],
  per_day: ["12-17", "12-18", "12-19", "12-20", "12-21", "12-22", "12-23"].map((d, i) => ({ day: `2026-${d}`, count: i % 3 })),
};
const TITLES = ["Tickets by category", "How tickets were handled", "Open tickets per team member", "Tickets per day"];

describe("Analytics At a glance and suggested questions", () => {
  beforeEach(() => { api.ask.mockReset(); api.analyticsOverview.mockReset(); api.analyticsOverview.mockResolvedValue(OVERVIEW); });

  it("shows four charts with a title, a caption and an updated note, without asking the AI", async () => {
    const { container } = render(<Analytics />);
    for (const title of TITLES) {
      const card = await screen.findByRole("region", { name: title });
      expect(card.querySelector("p.meta").textContent.length).toBeGreaterThan(10);
      expect(within(card).getByText("Updated just now")).toBeTruthy();
    }
    expect(screen.getByText("At a glance")).toBeTruthy();
    expect(container.querySelectorAll(".recharts-wrapper > .recharts-surface").length).toBe(4);
    const legend = within(screen.getByRole("region", { name: "Tickets by category" }));
    expect(legend.getByText("50% · 10")).toBeTruthy();
    expect(api.ask).not.toHaveBeenCalled();
    expect(api.analyticsOverview).toHaveBeenCalledTimes(1);
  });

  it("says No tickets yet in each chart when the database is empty", async () => {
    api.analyticsOverview.mockResolvedValue({ total_tickets: 0, categories: [], handled: OVERVIEW.handled.map((h) => ({ ...h, count: 0 })), open_by_member: [{ name: "Unassigned", count: 0 }], per_day: OVERVIEW.per_day.map((d) => ({ ...d, count: 0 })) });
    render(<Analytics />);
    await screen.findByText("At a glance");
    expect(screen.getAllByText("No tickets yet").length).toBe(4);
  });

  it("shows four suggested questions; clicking one fills the box and asks it", async () => {
    let finish;
    api.ask.mockReturnValue(new Promise((r) => { finish = r; }));
    render(<Analytics />);
    const chips = within(screen.getByLabelText("Suggested questions")).getAllByRole("button");
    expect(chips.map((c) => c.textContent)).toEqual([
      "Which category has the most high-priority tickets?", "How many open tickets does each team member have?",
      "What share of tickets did the AI answer automatically?", "Which day this week had the most tickets?"]);
    fireEvent.click(chips[2]);
    expect(api.ask).toHaveBeenCalledWith("What share of tickets did the AI answer automatically?");
    expect(screen.getByPlaceholderText(/e\.g\./).value).toBe("What share of tickets did the AI answer automatically?");
    finish({ answer: "AI answered 30%.", queries: [], table: null });
    expect(await screen.findByText("AI answered 30%.")).toBeTruthy();
    await waitFor(() => expect(screen.getByPlaceholderText(/e\.g\./).value).toBe(""));
  });

  it("lists the newest answer first and above At a glance", async () => {
    api.ask.mockResolvedValueOnce({ answer: "First answer.", queries: [], table: null }).mockResolvedValueOnce({ answer: "Second answer.", queries: [], table: null });
    render(<Analytics />);
    const chips = within(screen.getByLabelText("Suggested questions")).getAllByRole("button");
    fireEvent.click(chips[0]);
    await screen.findByText("First answer.");
    fireEvent.click(screen.getAllByRole("button").find((b) => b.textContent === chips[1].textContent));
    await screen.findByText("Second answer.");
    const order = [...document.querySelectorAll(".card .a, .glance-title")].map((n) => n.textContent);
    expect(order.slice(0, 3)).toEqual(["Second answer.", "First answer.", "At a glance"]);
  });

  it("still shows the page and says so when the overview cannot load", async () => {
    api.analyticsOverview.mockRejectedValue(new Error("boom"));
    render(<Analytics />);
    expect(await screen.findByText("The overview could not be loaded.")).toBeTruthy();
    expect(screen.getByText("Ask")).toBeTruthy();
  });

  it("explains Answered by AI as answered automatically", async () => {
    render(<Analytics />);
    const card = await screen.findByRole("region", { name: "How tickets were handled" });
    expect(within(card).getByText(/answered automatically, including the fixed off-topic and test replies/)).toBeTruthy();
  });

  it("shows a 0 label for a team member with no open tickets", async () => {
    api.analyticsOverview.mockResolvedValue({ ...OVERVIEW, open_by_member: [{ name: "Anita Rao", count: 4 }, { name: "Sara Thomas", count: 0 }, { name: "Unassigned", count: 0 }] });
    render(<Analytics />);
    const card = await screen.findByRole("region", { name: "Open tickets per team member" });
    const labels = () => [...card.querySelectorAll("text")].map((t) => t.textContent);
    await waitFor(() => expect(labels().filter((t) => t === "0").length).toBeGreaterThanOrEqual(3));   // two bar labels and the axis start
  });

  it("never shows the word Claude", async () => {
    const { container } = render(<Analytics />);
    await screen.findByRole("region", { name: "Tickets per day" });
    expect(container.textContent).not.toMatch(/Claude/i);
  });
});
