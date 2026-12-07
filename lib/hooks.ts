// Client-side polling hooks for the dashboard.
// Port of dashboard.py load() (2940-2955) and polling intervals (3441-3443).

import { useState, useEffect, useRef } from 'react';

export interface PollResult<T> {
  data: T | null;
  error: string | null;
  degraded: boolean;
  reload: (force?: boolean) => void;
}

export function usePoll<T>(url: string, ms: number): PollResult<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const intervalRef = useRef<NodeJS.Timeout | null>(null);

  const poll = async (force = false) => {
    try {
      const fetchUrl = force ? url + (url.includes('?') ? '&' : '?') + 'refresh=1' : url;
      const res = await fetch(fetchUrl);
      if (!res.ok) {
        const payload = await res.json().catch(() => ({}));
        throw new Error(payload.error || `Request failed (${res.status})`);
      }
      const payload = (await res.json()) as T & { degraded?: boolean };
      setData(payload);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  useEffect(() => {
    poll();
    intervalRef.current = setInterval(() => poll(), ms);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [url, ms]);

  return {
    data,
    error,
    degraded: data && typeof data === 'object' && 'degraded' in data ? (data as any).degraded : false,
    reload: poll,
  };
}
