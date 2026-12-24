"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { percent } from "@/lib/words";

/** Loads something, and again with reload(). */
export function useLoaded<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(
    () =>
      load()
        .then((value) => {
          setData(value);
          setError(null);
        })
        .catch((reason: Error) => setError(reason.message)),
    [load],
  );
  useEffect(() => {
    void reload();
  }, [reload]);
  return { data, error, reload };
}

export function Problem({ children }: { children: ReactNode }) {
  return (
    <p className="problem" role="alert">
      {children}
    </p>
  );
}

export function Waiting() {
  return <p className="text-soft">Loading…</p>;
}

/** Pass rate as a mark on a line from 0 to 100, with the range in which the true rate lies. */
export function Range({ rate, low, high }: { rate: number; low: number; high: number }) {
  return (
    <span className="range" title={`${percent(rate)}, true rate between ${percent(low)} and ${percent(high)}`}>
      <i style={{ left: `${100 * low}%`, width: `${100 * (high - low)}%` }} />
      <b style={{ left: `${100 * rate}%` }} />
    </span>
  );
}

export function Stamp({ text, tone }: { text: string; tone: "good" | "bad" | "soft" }) {
  return <span className={`stamp ${tone}`}>{text}</span>;
}
