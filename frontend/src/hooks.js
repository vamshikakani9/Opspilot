import { useCallback, useEffect, useRef, useState } from "react";

/** Load data with `fn`, refresh every `ms` (0 = no polling), and expose loading/error/reload. */
export function useLoad(fn, deps = [], ms = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  const busy = useRef(false);

  const reload = useCallback(async () => {
    busy.current = true;
    try {
      setData(await fnRef.current());
      setError("");
    } catch (e) {
      setError(e.message);
    }
    busy.current = false;
    setLoading(false);
  }, []);

  useEffect(() => {
    setLoading(true);
    reload();
    if (!ms) return undefined;
    const t = setInterval(() => { if (!busy.current) reload(); }, ms);   // a tick is skipped while the last request is still running, so a slow answer is never asked for twice
    return () => clearInterval(t);
  }, [...deps, ms]); // eslint-disable-line react-hooks/exhaustive-deps

  return { data, error, loading, reload };
}

export function useStoredState(key, initial) {
  const [v, setV] = useState(() => {
    try { return localStorage.getItem(key) ?? initial; } catch { return initial; }
  });
  const set = (x) => {
    setV(x);
    try { localStorage.setItem(key, x); } catch { /* storage unavailable */ }
  };
  return [v, set];
}

export const fmt = (iso) => (iso ? new Date(iso + (iso.endsWith("Z") ? "" : "Z")).toLocaleString() : "");

/** "5 min ago" style age for an ISO timestamp from the API (UTC without a Z). Older than 30 days shows the date. */
export function ago(iso, now = Date.now()) {
  if (!iso) return "";
  const t = new Date(iso + (iso.endsWith("Z") ? "" : "Z")).getTime();
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, Math.floor((now - t) / 1000));
  if (s < 60) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} hr ago`;
  const d = Math.floor(h / 24);
  return d < 30 ? `${d} day${d === 1 ? "" : "s"} ago` : new Date(t).toLocaleDateString();
}
