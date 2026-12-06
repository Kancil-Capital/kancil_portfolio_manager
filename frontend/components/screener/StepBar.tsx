import { useEffect, useRef, useState } from "react";

import type { ScreenerRun } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { STEPS, type StepKey, regionLabel, stepCounts } from "@/lib/screener";

// Counts ease to their new value, so a threshold change visibly moves the funnel
function AnimatedNumber({ value }: { value: number }) {
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  useEffect(() => {
    const start = performance.now();
    const begin = from.current;
    let frame = 0;
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / 420);
      setShown(Math.round(begin + (value - begin) * (1 - Math.pow(1 - p, 3))));
      if (p < 1) frame = requestAnimationFrame(tick);
      else from.current = value;
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return <>{shown}</>;
}

function Bar({ pct, color }: { pct: number; color: string }) {
  return (
    <div className="mt-2 h-1 overflow-hidden rounded-full bg-white/[0.06]">
      <div className="h-full rounded-full transition-all" style={{ width: `${pct}%`, background: color }} />
    </div>
  );
}

export function StepBar({ run, step, onSelect }: {
  run: ScreenerRun;
  step: StepKey;
  onSelect: (key: StepKey) => void;
}) {
  const total = run.companies.length;
  const counts = stepCounts(run);
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-[0.8fr_repeat(4,1fr)]">
      <div className="rounded-xl border border-dashed border-[#2b3646] px-3.5 py-3">
        <p className="text-[11.5px] text-[#9ca3af]">{run.theme} universe</p>
        <p className="mt-1 font-mono text-2xl font-medium text-[#f9fafb]">{total}</p>
        <p className="text-[11.5px] text-[#6b7280]">
          {run.regions.map(regionLabel).join(" + ")} · CIO theme
        </p>
        <Bar pct={100} color="#3987e5" />
      </div>
      {STEPS.map((s) => {
        const on = s.key === step;
        return (
          <button
            key={s.key}
            type="button"
            onClick={() => onSelect(s.key)}
            aria-current={on ? "step" : undefined}
            className="rounded-xl border px-3.5 py-3 text-left transition-colors hover:border-[#3b82f6]"
            style={{
              borderColor: on ? "#3b82f6" : "#2b3646",
              background: on ? "linear-gradient(180deg, rgba(59,130,246,.14), #1f2937)" : "#1f2937",
              boxShadow: on ? "0 0 0 1px rgba(59,130,246,.35)" : undefined,
            }}
          >
            <p className="flex items-center gap-1.5 truncate text-[11.5px] text-[#9ca3af]">
              <span
                className="inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full font-mono text-[10.5px] text-[#f9fafb]"
                style={{ background: on ? "#3b82f6" : "#374151" }}
              >
                {s.n}
              </span>
              {s.label}
            </p>
            <p className="mt-1 font-mono text-2xl font-medium text-[#f9fafb]">
              <AnimatedNumber value={counts[s.key].count} />
            </p>
            <p className="truncate text-[11.5px] text-[#6b7280]">{counts[s.key].detail}</p>
            <Bar pct={total ? (counts[s.key].count / total) * 100 : 0} color={s.color} />
          </button>
        );
      })}
    </div>
  );
}
