import { useCallback, useEffect, useRef, useState } from "react";

/** Load data with `fn`, refresh every `ms` (0 = no polling), and expose loading/error/reload. */
export function useLoad(fn, deps = [], ms = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  const reload = useCallback(async () => {
    try {
      setData(await fnRef.current());
      setError("");
    } catch (e) {
      setError(e.message);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    setLoading(true);
    reload();
    if (!ms) return undefined;
    const t = setInterval(reload, ms);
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
