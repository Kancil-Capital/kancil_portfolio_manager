"use client";

import { useState } from "react";
import type { DailyMatchCount } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { formatUtcDay } from "./searchState";

const BAR_COLOR = "var(--color-brand)";
const HEIGHT = 88;

function articles(n: number) {
  return `${n} article${n === 1 ? "" : "s"}`;
}

/**
 * Matching articles per UTC day, one column per day, rendered exactly as the backend
 * sends them (every day in the window, zeros included). One series, so no legend:
 * the panel title names it. Hover or keyboard (arrow keys) shows each day's count.
 */
export function DailyStrip({ daily }: { daily: DailyMatchCount[] }) {
  const [active, setActive] = useState<number | null>(null);
  if (daily.length === 0) return null;

  const max = Math.max(1, ...daily.map((d) => d.count));
  const shown = active === null ? null : daily[active];

  function onKeyDown(e: React.KeyboardEvent) {
    const last = daily.length - 1;
    const moves: Record<string, number> = {
      ArrowLeft: Math.max(0, (active ?? last + 1) - 1),
      ArrowRight: Math.min(last, (active ?? -1) + 1),
      Home: 0,
      End: last,
    };
    if (e.key in moves) {
      e.preventDefault();
      setActive(moves[e.key]);
    }
  }

  return (
    <div className="px-5 pb-4 pt-5">
      <div className="mb-2 flex items-center justify-between text-[10px]" style={{ color: "#6b7280" }}>
        <span className="font-mono">max {max}/day</span>
        <span aria-live="polite" className="font-mono" style={{ color: "#d1d5db" }}>
          {shown ? `${formatUtcDay(shown.date)} (UTC) · ${articles(shown.count)}` : ""}
        </span>
      </div>

      <div
        role="group"
        aria-roledescription="bar chart"
        aria-label={`Matching articles per UTC day, ${formatUtcDay(daily[0].date)} to ${formatUtcDay(daily[daily.length - 1].date)}. Use the arrow keys to read each day.`}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
        onMouseLeave={() => setActive(null)}
        className="flex items-end gap-[2px] rounded outline-none focus-visible:ring-1 focus-visible:ring-brand"
        style={{ height: HEIGHT }}
      >
        {daily.map((d, i) => (
          // The whole column is the hover target, so zero and tiny days are easy to hit
          <div
            key={d.date}
            onMouseEnter={() => setActive(i)}
            className="flex h-full flex-1 items-end justify-center"
            style={{ background: active === i ? "#37415160" : undefined }}
          >
            {d.count > 0 && (
              <div
                className="w-full max-w-6 rounded-t"
                style={{
                  height: `${Math.max(3, (d.count / max) * HEIGHT)}px`,
                  background: BAR_COLOR,
                  opacity: active === null || active === i ? 1 : 0.55,
                }}
              />
            )}
          </div>
        ))}
      </div>

      {/* Baseline + first/last dates */}
      <div className="h-px w-full" style={{ background: "#4b5563" }} />
      <div className="mt-1.5 flex justify-between font-mono text-[10px]" style={{ color: "#6b7280" }}>
        <span>{formatUtcDay(daily[0].date)}</span>
        <span>dates in UTC</span>
        <span>{formatUtcDay(daily[daily.length - 1].date)}</span>
      </div>

      {/* Table view for screen readers */}
      <table className="sr-only">
        <caption>Matching articles per UTC day</caption>
        <thead>
          <tr><th scope="col">Date (UTC)</th><th scope="col">Articles</th></tr>
        </thead>
        <tbody>
          {daily.map((d) => (
            <tr key={d.date}><td>{d.date}</td><td>{d.count}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
