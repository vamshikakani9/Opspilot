import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ago, fmt, useLoad, useStoredState } from "../hooks.js";

afterEach(() => vi.useRealTimers());

describe("useStoredState", () => {
  it("uses the initial value, then persists changes", () => {
    const { result } = renderHook(() => useStoredState("k", "init"));
    expect(result.current[0]).toBe("init");
    act(() => result.current[1]("changed"));
    expect(result.current[0]).toBe("changed");
    expect(localStorage.getItem("k")).toBe("changed");
  });

  it("restores a stored value on mount", () => {
    localStorage.setItem("k", "saved");
    const { result } = renderHook(() => useStoredState("k", "init"));
    expect(result.current[0]).toBe("saved");
  });

  it("still works when storage is unavailable", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    const { result } = renderHook(() => useStoredState("k", "init"));
    expect(result.current[0]).toBe("init");
    act(() => result.current[1]("still-updates"));
    expect(result.current[0]).toBe("still-updates");
  });
});

describe("useLoad", () => {
  it("loads data and clears loading", async () => {
    const { result } = renderHook(() => useLoad(async () => ({ n: 1 }), []));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toEqual({ n: 1 }));
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBe("");
  });

  it("exposes the error message and recovers on reload", async () => {
    const fn = vi.fn().mockRejectedValueOnce(new Error("boom")).mockResolvedValue("fine");
    const { result } = renderHook(() => useLoad(fn, []));
    await waitFor(() => expect(result.current.error).toBe("boom"));
    await act(async () => { await result.current.reload(); });
    expect(result.current.data).toBe("fine");
    expect(result.current.error).toBe("");
  });

  it("refetches when dependencies change", async () => {
    const fn = vi.fn(async () => "x");
    const { rerender } = renderHook(({ dep }) => useLoad(fn, [dep]), { initialProps: { dep: 1 } });
    await waitFor(() => expect(fn).toHaveBeenCalledTimes(1));
    rerender({ dep: 2 });
    await waitFor(() => expect(fn).toHaveBeenCalledTimes(2));
  });

  it("polls on an interval and stops after unmount", async () => {
    vi.useFakeTimers();
    const fn = vi.fn(async () => "x");
    const { unmount } = renderHook(() => useLoad(fn, [], 1000));
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(fn.mock.calls.length).toBeGreaterThanOrEqual(4);
    unmount();
    const calls = fn.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(fn.mock.calls.length).toBe(calls);
  });
});

describe("fmt", () => {
  it("returns an empty string for missing values", () => {
    expect(fmt(null)).toBe("");
    expect(fmt("")).toBe("");
  });

  it("treats database timestamps as UTC", () => {
    expect(fmt("2026-01-02T03:04:05")).toBe(new Date("2026-01-02T03:04:05Z").toLocaleString());
    expect(fmt("2026-01-02T03:04:05Z")).toBe(new Date("2026-01-02T03:04:05Z").toLocaleString());
  });
});

describe("ago", () => {
  const now = Date.parse("2026-06-15T12:00:00Z");
  const at = (ms) => new Date(now - ms).toISOString().replace("Z", "");   // the API sends UTC without a Z
  it("describes recent times in the largest sensible unit", () => {
    expect(ago(at(5_000), now)).toBe("just now");
    expect(ago(at(5 * 60_000), now)).toBe("5 min ago");
    expect(ago(at(59 * 60_000 + 59_000), now)).toBe("59 min ago");
    expect(ago(at(60 * 60_000), now)).toBe("1 hr ago");
    expect(ago(at(23 * 3600_000), now)).toBe("23 hr ago");
    expect(ago(at(24 * 3600_000), now)).toBe("1 day ago");
    expect(ago(at(3 * 24 * 3600_000), now)).toBe("3 days ago");
  });
  it("falls back to a date after a month, and copes with missing, odd or future input", () => {
    expect(ago(at(40 * 24 * 3600_000), now)).toMatch(/\d/);
    expect(ago(at(40 * 24 * 3600_000), now)).not.toMatch(/ago/);
    expect(ago("", now)).toBe("");
    expect(ago(null, now)).toBe("");
    expect(ago("not a date", now)).toBe("");
    expect(ago(at(-60_000), now)).toBe("just now");
    expect(ago(new Date(now - 120_000).toISOString(), now)).toBe("2 min ago");   // already has a Z
  });
});
