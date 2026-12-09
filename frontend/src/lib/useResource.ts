import { useCallback, useEffect, useRef, useState } from "react";
import { api, type RequestOptions } from "../api/client";

export interface Resource<T> {
  data: T | null;
  error: unknown;
  loading: boolean;
  reload: () => Promise<void>;
  setData: (value: T | null) => void;
}

/**
 * Loads one thing from the API and keeps it. Re-loads when the path or query change, ignores answers from calls that were
 * replaced meanwhile, and can poll (`pollMs`) while a condition holds, for example while documents are being indexed.
 */
export function useResource<T>(path: string | null, query?: RequestOptions["query"], opts: { pollMs?: number; poll?: (data: T) => boolean } = {}): Resource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(path !== null);
  const latest = useRef(0);
  const shownPath = useRef(path);
  const key = JSON.stringify(query ?? {});
  const { pollMs, poll } = opts;

  const load = useCallback(async (quiet = false) => {
    if (path === null) return;
    const id = ++latest.current;
    if (!quiet) setLoading(true);
    try {
      const result = await api<T>(path, { query: JSON.parse(key) });
      if (id !== latest.current) return;
      setData(result);
      setError(null);
    } catch (e) {
      if (id !== latest.current) return;
      setError(e);
    } finally {
      if (id === latest.current) setLoading(false);
    }
  }, [path, key]);

  useEffect(() => {
    // a different resource clears the old data; a new filter or page keeps it on screen until the answer arrives
    if (shownPath.current !== path) { setData(null); shownPath.current = path; }
    void load();
    return () => { latest.current++; };
  }, [load]);

  useEffect(() => {
    if (!pollMs || !poll || !data || !poll(data)) return;
    const t = setTimeout(() => void load(true), pollMs);
    return () => clearTimeout(t);
  }, [data, pollMs, poll, load]);

  return { data, error, loading, reload: () => load(true), setData };
}
