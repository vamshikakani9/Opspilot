import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode, cloneElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import Usage, { dailyRows, donutSlices, speedTicks, tokenRows } from "../pages/Usage.jsx";
import { compact, featureName, friendlyError, inRange, money } from "../usageFormat.js";

vi.mock("../api.js", () => ({ api: { usage: vi.fn() } }));
// jsdom has no layout, so the responsive wrapper is given a fixed size.
vi.mock("recharts", async (orig) => {
  const actual = await orig();
  // The axis, legend and chart components also record the props they were given, so tests can check how each chart is set up.
  const spy = (name, Real) => (props) => { (globalThis.__charts ||= []).push({ name, props }); return <Real {...props} />; };
  return { ...actual, ResponsiveContainer: ({ children }) => cloneElement(children, { width: 600, height: 260 }),
    BarChart: spy("BarChart", actual.BarChart), XAxis: spy("XAxis", actual.XAxis), YAxis: spy("YAxis", actual.YAxis), Legend: spy("Legend", actual.Legend) };
});
/** Returns the recorded props of every component with this name. */
const seen = (name) => (globalThis.__charts || []).filter((c) => c.name === name).map((c) => c.props);

const NOW = new Date().toISOString().replace("T", " ").slice(0, 23);
const OLD = "2020-01-01 10:00:00.000";
const row = (feature, cost, extra = {}) => ({ feature, requests: 10, total_tokens: 100000, input_tokens: 80000, output_tokens: 20000, cost_usd: cost, avg_latency_ms: 2500, errors: 0, ...extra });
const DATA = {
  days: 7,
  totals: { requests: 20, input_tokens: 400000, output_tokens: 128000, total_tokens: 528000, cost_usd: 1.11, avg_latency_ms: 2500, errors: 1 },
  by_feature: [row("auto_triage", 0.6), row("auto_draft", 0.4), row("reviewer", 0.11, { errors: 1 })],
  by_model: [], tickets_created: 10,
  daily: [{ day: "2026-12-01", requests: 20, total_tokens: 528000, cost_usd: 1.11 }],
  daily_by_feature: [{ day: "2026-12-01", feature: "auto_triage", cost_usd: 0.6 }, { day: "2026-12-01", feature: "auto_draft", cost_usd: 0.51 }],
  recent_errors: [
    { created_at: NOW, feature: "reviewer", error: "AuthenticationError: invalid x-api-key" },
    { created_at: OLD, feature: "triage", error: "RateLimitError: boom" },
  ],
};

beforeEach(() => { globalThis.__charts = []; api.usage.mockReset(); api.usage.mockResolvedValue(DATA); });

describe("Usage page", () => {
  it("shows the six headline cards with plain captions", async () => {
    render(<Usage />);
    expect(await screen.findByText("Total AI cost")).toBeTruthy();
    expect(screen.getByText("$1.11")).toBeTruthy();
    expect(screen.getByText("Average cost per ticket")).toBeTruthy();
    expect(screen.getByText("$0.11")).toBeTruthy();
    expect(screen.getByText("528k")).toBeTruthy();
    expect(screen.getByText("Words the AI read and wrote, roughly")).toBeTruthy();
    expect(screen.getByText("2.5 s")).toBeTruthy();
    expect(screen.getByText("95%")).toBeTruthy();
    expect(screen.getByText("AI requests")).toBeTruthy();
  });

  it("draws the four charts, each with a title and a caption, using plain feature names", async () => {
    const { container } = render(<Usage />);
    for (const title of ["Where the money goes", "Cost per day", "Tokens by feature", "Speed by feature"]) {
      const card = await screen.findByRole("region", { name: title });
      expect(within(card).getByText(title)).toBeTruthy();
      expect(card.querySelector("p.meta").textContent.length).toBeGreaterThan(10);
    }
    expect(container.querySelectorAll(".recharts-wrapper > .recharts-surface").length).toBe(4);
    const legend = within(screen.getByRole("region", { name: "Where the money goes" }));
    expect(legend.getByText("Ticket analysis")).toBeTruthy();
    expect(legend.getByText("54% · $0.60")).toBeTruthy();
    expect(legend.getByText("Reviewer check")).toBeTruthy();
    expect(screen.queryByText(/auto_triage|auto_draft/)).toBeNull();
  });

  it("uses the same colour for a feature in every chart", async () => {
    render(<Usage />);
    const legend = await screen.findByRole("region", { name: "Where the money goes" });
    const dot = [...legend.querySelectorAll("li")].find((li) => li.textContent.startsWith("Ticket analysis")).querySelector(".usage-dot");
    expect(dot.style.background).toBe("rgb(91, 61, 245)");
  });

  it("defaults to Last 7 days and offers the four plain ranges", async () => {
    render(<Usage />);
    await screen.findByText("Total AI cost");
    expect(api.usage).toHaveBeenCalledWith(7);
    for (const label of ["Today", "Last 7 days", "Last 30 days", "Last 90 days"]) expect(screen.getByRole("button", { name: label })).toBeTruthy();
    expect(screen.queryByText(/1 days/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Today" }));
    await waitFor(() => expect(api.usage).toHaveBeenLastCalledWith(1));
  });

  it("keeps errors collapsed, lists only those inside the range, and puts the raw text in a tooltip", async () => {
    render(<Usage />);
    const toggle = await screen.findByRole("button", { name: "Show errors (1)" });
    expect(screen.queryByText(/API key not accepted/)).toBeNull();
    fireEvent.click(toggle);
    const line = screen.getByText(/Reviewer check: API key not accepted/);
    expect(line.getAttribute("title")).toBe("AuthenticationError: invalid x-api-key");
    expect(screen.queryByText(/boom|RateLimit/)).toBeNull();
  });

  it("hides the details tables until asked", async () => {
    render(<Usage />);
    const toggle = await screen.findByRole("button", { name: "Show details" });
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getAllByRole("table").length).toBe(2);
    expect(screen.getByRole("button", { name: "Hide details" })).toBeTruthy();
  });

  it("says so when the period has no requests", async () => {
    api.usage.mockResolvedValue({ ...DATA, totals: { ...DATA.totals, requests: 0, total_tokens: 0, cost_usd: 0, errors: 0 }, by_feature: [], daily: [], daily_by_feature: [], recent_errors: [] });
    render(<Usage />);
    expect(await screen.findByText("No AI requests in this period")).toBeTruthy();
    expect(screen.queryByText("Total AI cost")).toBeNull();
  });

  it("falls back to one total bar when the token split is missing", async () => {
    api.usage.mockResolvedValue({ ...DATA, by_feature: DATA.by_feature.map(({ input_tokens, output_tokens, ...r }) => r) });
    render(<Usage />);
    const card = await screen.findByRole("region", { name: "Tokens by feature" });
    expect(within(card).getByText(/Tokens used by each feature/)).toBeTruthy();
    expect(within(card).queryByText("Tokens read (input)")).toBeNull();
  });

  it("never shows the word Claude and uses the new subtitle", async () => {
    const { container } = render(<Usage />);
    await screen.findByText("Total AI cost");
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    fireEvent.click(screen.getByRole("button", { name: "Show errors (1)" }));
    expect(container.textContent).not.toMatch(/Claude/i);
    expect(screen.getByText("What the AI costs, how much it reads and writes, and how fast it answers — recorded for every request.")).toBeTruthy();
  });
});

describe("Usage helpers", () => {
  it("maps feature keys to plain names and title-cases unknown ones", () => {
    expect(featureName("auto_reply")).toBe("Instant answers");
    expect(featureName("ask_docs")).toBe("Ask Docs");
    expect(featureName("triage")).toBe("Analysis (manual)");
    expect(featureName("my_new_thing")).toBe("My New Thing");
  });

  it("formats money and big numbers", () => {
    expect(money(1.114)).toBe("$1.11");
    expect(money(0.0054)).toBe("$0.005");
    expect(compact(528000)).toBe("528k");
    expect(compact(1250000)).toBe("1.3M");
    expect(compact(950)).toBe("950");
  });

  it("groups more than six features into five slices plus Other", () => {
    const rows = ["a", "b", "c", "d", "e", "f", "g"].map((k, i) => ({ feature: k, cost_usd: 10 - i }));
    const slices = donutSlices(rows);
    expect(slices.length).toBe(6);
    expect(slices[5]).toEqual({ name: "Other", value: 5 + 4 });
  });

  it("pivots daily cost per feature name", () => {
    const r = dailyRows([{ day: "2026-12-01" }], [{ day: "2026-12-01", feature: "auto_reply", cost_usd: 0.2 }]);
    expect(r).toEqual([{ day: "2026-12-01", "Instant answers": 0.2 }]);
  });

  it("writes a friendly line per error kind and checks the range", () => {
    expect(friendlyError("AuthenticationError: 401")).toBe("API key not accepted");
    expect(friendlyError("weird")).toBe("The AI request failed");
    expect(inRange("2026-12-23 10:00:00", 1, Date.parse("2026-12-23T12:00:00Z"))).toBe(true);
    expect(inRange("2026-12-20 10:00:00", 1, Date.parse("2026-12-23T12:00:00Z"))).toBe(false);
  });
});

describe("Usage page chart fixes", () => {
  it("adds a Reused (cached) segment so each token bar adds up to the total, and explains it", () => {
    const [r] = tokenRows([{ name: "Ticket analysis", total_tokens: 307171, input_tokens: 50321, output_tokens: 21943 }]);
    expect(r["Reused (cached, cheaper)"]).toBe(234907);
    expect(r["Tokens read (input)"] + r["Tokens written (output)"] + r["Reused (cached, cheaper)"]).toBe(307171);
    expect(tokenRows([{ name: "x", total_tokens: 10, input_tokens: 8, output_tokens: 9 }])[0]["Reused (cached, cheaper)"]).toBe(0);
  });

  it("shows the Reused legend entry and the caption that explains it", async () => {
    render(<Usage />);
    const card = await screen.findByRole("region", { name: "Tokens by feature" });
    expect(within(card).getByText("Reused (cached, cheaper)")).toBeTruthy();
    expect(within(card).getByText(/Reused tokens are text the AI had already seen/)).toBeTruthy();
    expect(card.querySelectorAll(".recharts-bar-rectangle").length).toBeGreaterThan(0);
  });

  it("puts every legend below its chart, not over the axis", async () => {
    render(<Usage />);
    await screen.findByRole("region", { name: "Cost per day" });
    const legends = seen("Legend");
    expect(legends.length).toBeGreaterThanOrEqual(2);
    expect(legends.every((l) => l.verticalAlign === "bottom")).toBe(true);
  });

  it("draws Tokens and Speed as horizontal bars with the feature names on the y-axis", async () => {
    render(<Usage />);
    await screen.findByRole("region", { name: "Speed by feature" });
    const vertical = seen("BarChart").filter((p) => p.layout === "vertical");
    expect(vertical.length).toBeGreaterThanOrEqual(2);
    const categories = seen("YAxis").filter((p) => p.type === "category");
    expect(categories.length).toBe(2);
    for (const y of categories) expect(y.dataKey === "name" && y.width >= 140 && y.tick.fontSize >= 13).toBe(true);
  });

  it("uses round speed ticks (0, 1, 2, 3, 4 seconds)", async () => {
    expect(speedTicks(3.8)).toEqual([0, 1, 2, 3, 4]);
    expect(speedTicks(2.85)).toEqual([0, 1, 2, 3]);
    expect(speedTicks(0.2)).toEqual([0, 1]);
    expect(speedTicks(12)).toEqual([0, 2, 4, 6, 8, 10, 12]);
    api.usage.mockResolvedValue({ ...DATA, by_feature: [row("auto_triage", 0.6, { avg_latency_ms: 3800 }), row("auto_draft", 0.4, { avg_latency_ms: 1900 })] });
    render(<Usage />);
    await screen.findByRole("region", { name: "Speed by feature" });
    const speedAxis = seen("XAxis").find((p) => p.ticks);
    expect(speedAxis.ticks).toEqual([0, 1, 2, 3, 4]);
    expect(speedAxis.domain).toEqual([0, 4]);
  });

  it("lists every day of the range, with zero for days without requests", () => {
    const now = Date.parse("2026-12-23T12:00:00Z");
    const rows = dailyRows([{ day: "2026-12-22" }], [{ day: "2026-12-22", feature: "auto_reply", cost_usd: 0.5 }], 7, now);
    expect(rows.map((r) => r.day)).toEqual(["2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"]);
    expect(rows[5]["Instant answers"]).toBe(0.5);
    expect(rows[0]["Instant answers"]).toBeUndefined();
  });

  it("draws one cost bar group per day of the selected range", async () => {
    render(<Usage />);
    const card = await screen.findByRole("region", { name: "Cost per day" });
    expect(card.querySelectorAll(".recharts-xAxis .recharts-cartesian-axis-tick").length).toBeGreaterThanOrEqual(2);
    expect(dailyRows(DATA.daily, DATA.daily_by_feature, 7).length).toBeGreaterThanOrEqual(7);
  });

  it("asks the API once on load, even when the page mounts its effect twice", async () => {
    render(<StrictMode><Usage /></StrictMode>);
    await screen.findByText("Total AI cost");
    expect(api.usage).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Last 30 days" }));
    await waitFor(() => expect(api.usage).toHaveBeenCalledTimes(2));
    expect(api.usage).toHaveBeenLastCalledWith(30);
  });
});
