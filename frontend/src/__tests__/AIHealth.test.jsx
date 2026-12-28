import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import AIHealth, { changeText, count, countText, money, show, thresholdText } from "../pages/AIHealth.jsx";

vi.mock("../api.js", () => ({ api: { aiHealth: vi.fn(), aiHealthExamples: vi.fn() } }));

const tile = (over) => ({ key: "reviewer_hold_rate", label: "Reviewer holds", group: "Quality", unit: "%", what: "Share of AI replies the reviewer held.", value: 8.3, sample: 24, num: 2, light: "green", previous: 12.5, change: -4.2,
  threshold: { direction: "lower", amber: 15, red: 25 }, detail: {}, previous_small: false, ...over });
const PAGE = {
  period: "7d", label: "Last 7 days (UTC)", from: "2027-03-04T00:00:00", to: "2027-03-10T15:00:00", min_sample: 10, summary: "1 metric needs attention", attention: ["edit_rate"], measuring_since: "2027-03-08", empty: false,
  tiles: [
    tile(),
    tile({ key: "edit_rate", label: "Drafts edited by staff", value: 55, sample: 11, num: 6, light: "amber", change: 5, previous: 50, detail: { unchanged: 5, edited: 5, rejected: 1, changed_pct: 30 }, threshold: { direction: "lower", amber: 40, red: 60 } }),
    tile({ key: "latency_p95", label: "Response time (slowest 5%)", group: "Efficiency", unit: "s", value: 12.5, sample: 40, num: undefined, light: "green", detail: { median: 3.2 } }),
    tile({ key: "cost_per_ticket", label: "Cost per ticket or chat", group: "Efficiency", unit: "$", value: 1.654, sample: 12, light: "green", num: undefined, change: 0, previous: 1.654, previous_small: false }),
    tile({ key: "cache_hit_rate", label: "Prompt cache hits", group: "Efficiency", value: 38.1, sample: 50, num: 800, light: "info", detail: { tokens: 2100 }, threshold: { direction: "higher", amber: null, red: null } }),
    tile({ key: "guardrails", label: "Guardrail triggers", group: "Safety", unit: "", value: 5, sample: 30, num: undefined, light: "info", detail: { injection: 1, wording: 1, vendor: 2, holds: 1 }, threshold: { direction: "lower", amber: null, red: null } }),
  ],
  waiting: [{ key: "photo_override_rate", label: "Photo checks overridden", group: "Quality" }],
  by_version: [{ area: "Reviewer", prompt: "reviewer_system", version: "v2", cases: 24, measure: "held by the reviewer", value: 8.3 }, { area: "AI drafts", prompt: "draft_system", version: "unknown", cases: 3, measure: "edited or rejected by staff", value: null }],
  hold_reasons: [{ reason: "Promise, offer or money", count: 2, share: 66.7 }, { reason: "Other", count: 1, share: 33.3 }],
  handoff_reasons: [{ reason: "AI auto-reply switched off", count: 4, share: 100 }],
  response_times: [{ feature: "auto_reply", calls: 12, errors: 1, median_s: 3.2, p95_s: 12.5 }],
};

beforeEach(() => { vi.resetAllMocks(); api.aiHealth.mockResolvedValue(PAGE); api.aiHealthExamples.mockResolvedValue({ examples: [] }); });

describe("formatting helpers", () => {
  it("shows numbers with their unit and a dash for nothing", () => {
    expect([show(8.3, "%"), show(12.5, "s"), show(0.0421, "$"), show(5, ""), show(null, "%")]).toEqual(["8.3%", "12.5 s", "$0.04", "5", "–"]);
    expect([money(1.654), money(1234.5), count(227905), count(809366), count(null)]).toEqual(["$1.65", "$1,234.50", "227,905", "809,366", "–"]);
    expect(countText(tile({ num: 227905, sample: 809366 }))).toBe("227,905 of 809,366");
  });
  it("words the target and the change", () => {
    expect(thresholdText(tile())).toBe("Share of AI replies the reviewer held. Green up to 15%, amber up to 25%, red above 25%.");
    expect(thresholdText(tile({ unit: "%", threshold: { direction: "higher", amber: 20, red: 5 } }))).toContain("Green from 20% up, amber down to 5%, red below 5%");
    expect(thresholdText(tile({ threshold: { direction: "lower", amber: null, red: null } }))).toContain("never shows a colour");
    expect([changeText(tile({ change: -4.2 })), changeText(tile({ change: 5 })), changeText(tile({ change: 0 })), changeText(tile({ change: null })), changeText(tile({ change: null, previous_small: true }))]).toEqual([
      "▼ 4.2 pts vs the previous period", "▲ 5 pts vs the previous period", "No change vs the previous period", "No previous period to compare", "Previous period too small to compare"]);
  });
  it("words the count behind each kind of number", () => {
    expect(countText(tile())).toBe("2 of 24");
    expect(countText(PAGE.tiles[1])).toBe("5 unchanged · 5 edited · 1 rejected");
    expect(countText(PAGE.tiles[4])).toBe("800 of 2,100 input tokens");
    expect(countText(tile({ key: "spend_vs_cap", value: 25, detail: { spent: 0.5, cap: 2 } }))).toBe("$0.50 of $2.00 cap");
    expect(countText(tile({ key: "edit_rate", sample: 0 }))).toBe("");
  });
});

describe("the AI Health page", () => {
  it("shows the summary, the period in UTC and every tile with its words, count, change and target on hover", async () => {
    render(<AIHealth />);
    expect((await screen.findByRole("status")).textContent).toBe("1 metric needs attention");
    expect(screen.getByRole("button", { name: "Last 7 days (UTC)" }).getAttribute("aria-pressed")).toBe("true");
    const holds = screen.getByRole("button", { name: /Reviewer holds: 8.3%/ });
    expect(holds.textContent).toContain("On target");
    expect(holds.textContent).toContain("2 of 24");
    expect(holds.textContent).toContain("▼ 4.2 pts vs the previous period");
    expect(holds.getAttribute("title")).toContain("Green up to 15%, amber up to 25%, red above 25%");
    expect(screen.getByRole("button", { name: /Drafts edited by staff/ }).textContent).toContain("Needs a look");
    expect(within(screen.getByRole("region", { name: "Safety" })).getByRole("button", { name: /Guardrail triggers/ }).textContent).toContain("1 injection · 1 wording · 2 vendor name · 1 reviewer holds");
    expect(screen.queryByText(/Claude/)).toBeNull();
  });

  it("hides a tile that has too few cases and names it in one quiet line under its section", async () => {
    render(<AIHealth />);
    await screen.findByRole("status");
    expect(screen.queryByRole("button", { name: /Photo checks overridden/ })).toBeNull();
    expect(screen.queryByText(/Not enough data yet \(/)).toBeNull();
    expect(within(screen.getByRole("region", { name: "Quality" })).getByText("Waiting for more data: Photo checks overridden.")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Efficiency" })).queryByText(/Waiting for more data/)).toBeNull();
    expect(document.querySelector(".ah-grey")).toBeNull();
  });

  it("shows only a heading and the waiting line for a section with no visible tiles, and a tile appears by itself once it has data", async () => {
    api.aiHealth.mockResolvedValue({ ...PAGE, tiles: PAGE.tiles.filter((t) => t.group !== "Efficiency"), waiting: [...PAGE.waiting, { key: "latency_p95", label: "Response time (slowest 5%)", group: "Efficiency" }, { key: "cost_per_ticket", label: "Cost per ticket or chat", group: "Efficiency" }] });
    render(<AIHealth />);
    const eff = await screen.findByRole("region", { name: "Efficiency" });
    expect(within(eff).getByRole("heading", { name: "Efficiency" })).toBeTruthy();
    expect(within(eff).queryAllByRole("button").length).toBe(0);
    expect(within(eff).getByText("Waiting for more data: Response time (slowest 5%), Cost per ticket or chat.")).toBeTruthy();
    api.aiHealth.mockResolvedValue(PAGE);
    fireEvent.click(screen.getByRole("button", { name: "Today (UTC)" }));
    expect(await screen.findByRole("button", { name: /Cost per ticket or chat: \$1.65/ })).toBeTruthy();
  });

  it("says when edits are measured from while the edit tile is still waiting", async () => {
    api.aiHealth.mockResolvedValue({ ...PAGE, tiles: PAGE.tiles.filter((t) => t.key !== "edit_rate"), waiting: [{ key: "edit_rate", label: "Drafts edited by staff", group: "Quality" }] });
    render(<AIHealth />);
    expect(await screen.findByText("Waiting for more data: Drafts edited by staff. Edits are measured since 2027-03-08.")).toBeTruthy();
  });

  it("shows money to 2 decimals, thousands separators and a clear note when the previous period is too small", async () => {
    api.aiHealth.mockResolvedValue({ ...PAGE, tiles: [tile({ key: "reviewer_hold_rate", num: 227905, sample: 809366, value: 28.2, light: "red", change: null, previous: null, previous_small: true }), ...PAGE.tiles.slice(1)] });
    render(<AIHealth />);
    const holds = await screen.findByRole("button", { name: /Reviewer holds: 28.2%/ });
    expect(holds.textContent).toContain("227,905 of 809,366");
    expect(holds.textContent).toContain("Previous period too small to compare");
    expect(holds.textContent).not.toMatch(/[▲▼]/);
    expect(screen.getByRole("button", { name: /Cost per ticket or chat/ }).textContent).toContain("$1.65");
    expect(document.querySelector("svg")).toBeNull();
  });

  it("explains itself when there is no data at all", async () => {
    api.aiHealth.mockResolvedValue({ ...PAGE, empty: true, summary: "Not enough data yet to judge the AI", attention: [], by_version: [], hold_reasons: [], handoff_reasons: [], response_times: [], tiles: [], waiting: PAGE.tiles.map((t) => ({ key: t.key, label: t.label, group: t.group })) });
    render(<AIHealth />);
    expect(await screen.findByText("No AI activity in this period yet")).toBeTruthy();
    expect(screen.getByText(/fills in as the AI triages tickets/)).toBeTruthy();
    expect(screen.getByText("No cases in this period.")).toBeTruthy();
    expect(screen.getByText("The reviewer held nothing in this period.")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Not enough data yet to judge the AI");
  });

  it("changes the period and asks again, closing any open examples", async () => {
    render(<AIHealth />);
    await screen.findByRole("status");
    fireEvent.click(screen.getByRole("button", { name: "Last 30 days (UTC)" }));
    await waitFor(() => expect(api.aiHealth).toHaveBeenLastCalledWith("30d"));
    fireEvent.click(await screen.findByRole("button", { name: "Today (UTC)" }));
    await waitFor(() => expect(api.aiHealth).toHaveBeenLastCalledWith("today"));
  });

  it("opens the cases behind a tile, links each to its ticket and closes again", async () => {
    api.aiHealthExamples.mockResolvedValue({ examples: [{ at: "2027-03-10T12:00:00", ticket_id: 77, title: "Held (ticket): A fact is not in the sources", text: "The reply states hours that are not in the document." }, { at: "2027-03-10T11:00:00", ticket_id: null, title: "Held (chat): Other", text: "x" }] });
    const open = vi.fn();
    render(<AIHealth onOpenTicket={open} />);
    fireEvent.click(await screen.findByRole("button", { name: /Reviewer holds/ }));
    const panel = await screen.findByRole("region", { name: "Examples: Reviewer holds" });
    expect(api.aiHealthExamples).toHaveBeenCalledWith("reviewer_hold_rate", "7d");
    expect(await within(panel).findByText("The reply states hours that are not in the document.")).toBeTruthy();
    expect(within(panel).getAllByRole("button", { name: /Open ticket/ }).length).toBe(1);
    fireEvent.click(within(panel).getByRole("button", { name: "Open ticket #77" }));
    expect(open).toHaveBeenCalledWith(77);
    fireEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("region", { name: /Examples/ })).toBeNull();
  });

  it("says plainly when a tile has no examples and shows a failure in words", async () => {
    render(<AIHealth />);
    fireEvent.click(await screen.findByRole("button", { name: /Reviewer holds/ }));
    expect(await screen.findByText("Nothing to show for this period.")).toBeTruthy();
    api.aiHealthExamples.mockRejectedValue(new Error("Could not load examples."));
    fireEvent.click(screen.getByRole("button", { name: /Drafts edited by staff/ }));
    expect((await screen.findByRole("alert")).textContent).toBe("Could not load examples.");
  });

  it("lists the prompt versions with their share and the grouped reasons, Other included", async () => {
    render(<AIHealth />);
    const table = await screen.findByRole("region", { name: "By prompt version" });
    expect(within(table).getByText("reviewer_system")).toBeTruthy();
    expect(within(table).getByText("held by the reviewer")).toBeTruthy();
    expect(within(table).getAllByText("–").length).toBe(1);
    const reasons = screen.getByRole("region", { name: "Top hold reasons" });
    expect(within(reasons).getByText("Promise, offer or money")).toBeTruthy();
    expect(within(reasons).getByText("Other")).toBeTruthy();
    expect(within(reasons).getByText("AI auto-reply switched off")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Response time by feature" })).getByText("auto_reply")).toBeTruthy();
  });

  it("has no controls that change anything: only period buttons and tiles", async () => {
    render(<AIHealth />);
    await screen.findByRole("status");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(api.aiHealth).toHaveBeenCalledTimes(1);
  });

  it("shows a load failure in words", async () => {
    api.aiHealth.mockRejectedValue(new Error("The AI Health numbers could not be loaded."));
    render(<AIHealth />);
    expect((await screen.findByRole("alert")).textContent).toBe("The AI Health numbers could not be loaded.");
  });
});
