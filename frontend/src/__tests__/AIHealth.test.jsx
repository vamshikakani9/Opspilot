import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import AIHealth, { changeText, countText, show, thresholdText } from "../pages/AIHealth.jsx";

vi.mock("../api.js", () => ({ api: { aiHealth: vi.fn(), aiHealthExamples: vi.fn() } }));

const trend = (v) => [0, 1, 2, 3, 4, 5, 6].map((i) => ({ day: `2027-03-0${i + 1}`, value: v == null ? null : v + i, sample: v == null ? 0 : 12 }));
const tile = (over) => ({ key: "reviewer_hold_rate", label: "Reviewer holds", group: "Quality", unit: "%", what: "Share of AI replies the reviewer held.", value: 8.3, sample: 24, num: 2, light: "green", previous: 12.5, change: -4.2,
  threshold: { direction: "lower", amber: 15, red: 25 }, detail: {}, trend: trend(5), ...over });
const PAGE = {
  period: "7d", label: "Last 7 days (UTC)", from: "2027-03-04T00:00:00", to: "2027-03-10T15:00:00", min_sample: 10, summary: "1 metric needs attention", attention: ["edit_rate"], measuring_since: "2027-03-08", empty: false,
  tiles: [
    tile(),
    tile({ key: "edit_rate", label: "Drafts edited by staff", value: 55, sample: 11, num: 6, light: "amber", change: 5, previous: 50, detail: { unchanged: 5, edited: 5, rejected: 1, changed_pct: 30 }, threshold: { direction: "lower", amber: 40, red: 60 } }),
    tile({ key: "photo_override_rate", label: "Photo checks overridden", value: 66.7, sample: 3, num: 2, light: "grey", change: null, previous: null, trend: trend(null) }),
    tile({ key: "latency_p95", label: "Response time (slowest 5%)", group: "Efficiency", unit: "s", value: 12.5, sample: 40, num: undefined, light: "green", detail: { median: 3.2 } }),
    tile({ key: "cost_per_ticket", label: "Cost per ticket or chat", group: "Efficiency", unit: "$", value: 0.0421, sample: 9, light: "grey", num: undefined, change: 0, previous: 0.0421 }),
    tile({ key: "cache_hit_rate", label: "Prompt cache hits", group: "Efficiency", value: 38.1, sample: 50, num: 800, light: "info", detail: { tokens: 2100 }, threshold: { direction: "higher", amber: null, red: null } }),
    tile({ key: "guardrails", label: "Guardrail triggers", group: "Safety", unit: "", value: 5, sample: 30, num: undefined, light: "info", detail: { injection: 1, wording: 1, vendor: 2, holds: 1 }, threshold: { direction: "lower", amber: null, red: null } }),
  ],
  by_version: [{ area: "Reviewer", prompt: "reviewer_system", version: "v2", cases: 24, measure: "held by the reviewer", value: 8.3 }, { area: "AI drafts", prompt: "draft_system", version: "unknown", cases: 3, measure: "edited or rejected by staff", value: null }],
  hold_reasons: [{ reason: "Promise, offer or money", count: 2, share: 66.7 }, { reason: "Other", count: 1, share: 33.3 }],
  handoff_reasons: [{ reason: "AI auto-reply switched off", count: 4, share: 100 }],
  response_times: [{ feature: "auto_reply", calls: 12, errors: 1, median_s: 3.2, p95_s: 12.5 }],
};

beforeEach(() => { vi.resetAllMocks(); api.aiHealth.mockResolvedValue(PAGE); api.aiHealthExamples.mockResolvedValue({ examples: [] }); });

describe("formatting helpers", () => {
  it("shows numbers with their unit and a dash for nothing", () => {
    expect([show(8.3, "%"), show(12.5, "s"), show(0.0421, "$"), show(5, ""), show(null, "%")]).toEqual(["8.3%", "12.5 s", "$0.042", "5", "–"]);
  });
  it("words the target and the change", () => {
    expect(thresholdText(tile())).toBe("Share of AI replies the reviewer held. Green up to 15%, amber up to 25%, red above 25%.");
    expect(thresholdText(tile({ unit: "%", threshold: { direction: "higher", amber: 20, red: 5 } }))).toContain("Green from 20% up, amber down to 5%, red below 5%");
    expect(thresholdText(tile({ threshold: { direction: "lower", amber: null, red: null } }))).toContain("never shows a colour");
    expect([changeText(tile({ change: -4.2 })), changeText(tile({ change: 5 })), changeText(tile({ change: 0 })), changeText(tile({ change: null }))]).toEqual([
      "▼ 4.2 pts vs the previous period", "▲ 5 pts vs the previous period", "No change vs the previous period", "No previous period to compare"]);
  });
  it("words the count behind each kind of number", () => {
    expect(countText(tile())).toBe("2 of 24");
    expect(countText(PAGE.tiles[1])).toBe("5 unchanged · 5 edited · 1 rejected");
    expect(countText(PAGE.tiles[5])).toBe("800 of 2100 input tokens");
    expect(countText(tile({ key: "spend_vs_cap", value: 25, detail: { spent: 0.5, cap: 2 } }))).toBe("$0.5 of $2 cap");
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

  it("keeps a small sample grey with 'Not enough data yet', never red or green, and still shows the count", async () => {
    render(<AIHealth />);
    const photo = await screen.findByRole("button", { name: /Photo checks overridden/ });
    expect(photo.className).toContain("ah-grey");
    expect(photo.className).not.toMatch(/ah-(red|green|amber)/);
    expect(photo.textContent).toContain("Not enough data yet (3 of 10 needed)");
    expect(photo.textContent).toContain("2 of 3");
    expect(photo.textContent).toContain("No previous period to compare");
    expect(screen.getByRole("button", { name: /Cost per ticket or chat/ }).className).toContain("ah-grey");
  });

  it("says 'Measuring since <date>' on the edit tile while it has too few cases", async () => {
    api.aiHealth.mockResolvedValue({ ...PAGE, tiles: PAGE.tiles.map((t) => (t.key === "edit_rate" ? { ...t, sample: 4, light: "grey", value: 50 } : t)) });
    render(<AIHealth />);
    expect((await screen.findByRole("button", { name: /Drafts edited by staff/ })).textContent).toContain("Measuring since 2027-03-08");
  });

  it("explains itself when there is no data at all", async () => {
    api.aiHealth.mockResolvedValue({ ...PAGE, empty: true, summary: "Not enough data yet to judge the AI", attention: [], by_version: [], hold_reasons: [], handoff_reasons: [], response_times: [], tiles: PAGE.tiles.map((t) => ({ ...t, value: null, sample: 0, light: "grey", num: 0 })) });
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
