import { useState } from "react";
import { ChevronRight, Info } from "lucide-react";

import type { Filter, MetricDefinition } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { type Counts, formatMetric } from "@/lib/screener";

const MODES = {
  hard: { label: "HARD", style: "bg-[rgba(239,68,68,.16)] text-[#fca5a5]", tip: "Hard: failing companies are excluded" },
  soft: { label: "SOFT", style: "bg-[rgba(245,158,11,.16)] text-[#fcd34d]", tip: "Soft: failing companies are flagged but kept" },
  desc: { label: "DESC", style: "bg-[rgba(156,163,175,.14)] text-[#d1d5db]", tip: "Descriptive: shown only, no effect" },
} as const;
const MISSING = {
  exclude: "it cannot pass (treated as excluded)",
  flag: "it is flagged but not excluded",
  ignore: "nothing happens",
};
type Mode = keyof typeof MODES;

function condText(f: Filter, unit: string): string {
  if (unit === "flag") return "= active";
  if (f.threshold === null || f.threshold === undefined) return "shown only";
  if (Array.isArray(f.threshold)) return `${formatMetric(f.threshold[0], unit)}–${formatMetric(f.threshold[1], unit)}`;
  return `${f.op === "<=" ? "≤" : "≥"} ${formatMetric(f.threshold, unit)}`;
}

function Slider({ value, metric, onChange, label }: {
  value: number;
  metric: MetricDefinition;
  onChange: (v: number) => void;
  label: string;
}) {
  const [min, max, step] = metric.slider;
  return (
    <input type="range" aria-label={label} min={Math.min(min, value)} max={Math.max(max, value)} step={step}
      value={value} onChange={(e) => onChange(Number(e.target.value))}
      className="min-w-0 flex-1 accent-[#3b82f6]" />
  );
}

export function FilterRow({ filter: f, metric, counts, isNew, onChange, onMode, onReset, onRemove, onInfo }: {
  filter: Filter;
  metric: MetricDefinition;
  counts: Counts;
  isNew: boolean;
  onChange: (patch: Partial<Filter>) => void;
  onMode: (mode: Mode) => void;
  onReset?: () => void;
  onRemove: () => void;
  onInfo?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const mode = (f.mode ?? "soft") as Mode;
  const missing = f.missing ?? "flag";
  const total = counts.pass + counts.fail + counts.unknown || 1;
  const t = f.threshold;
  const link = "text-[11.5px] text-[#6b7280] underline decoration-dotted hover:text-[#f9fafb]";

  return (
    <div className={`border-b border-dashed border-[#2b3646] last:border-b-0 ${f.enabled === false ? "opacity-45" : ""}`}>
      <div className="flex cursor-pointer select-none items-center gap-2.5 p-2.5" onClick={() => setOpen(!open)}>
        <input type="checkbox" checked={f.enabled !== false} aria-label={`Enable ${metric.label}`}
          onClick={(e) => e.stopPropagation()} onChange={(e) => onChange({ enabled: e.target.checked })}
          className="h-[15px] w-[15px] accent-[#3b82f6]" />
        <span className="flex min-w-0 flex-1 items-center gap-1.5 text-[13px] font-medium text-[#f9fafb]">
          <span className="truncate">{metric.label}</span>
          {onInfo && (
            <button type="button" title="What is this?" aria-label={`What is ${metric.label}?`}
              onClick={(e) => { e.stopPropagation(); onInfo(); }} className="text-[#6b7280] hover:text-[#f9fafb]">
              <Info size={13} />
            </button>
          )}
          {isNew && <span className="rounded bg-[#3b82f6]/20 px-1.5 text-[10px] text-[#93c5fd]">added</span>}
        </span>
        <span className={`shrink-0 rounded-[5px] px-1.5 py-0.5 font-mono text-[9.5px] ${MODES[mode].style}`}>{MODES[mode].label}</span>
        <span className="min-w-[74px] shrink-0 text-right font-mono text-xs text-[#e5e7eb]">{condText(f, metric.unit)}</span>
        <span className="flex h-1.5 w-14 shrink-0 overflow-hidden rounded-[3px] bg-white/[0.06]"
          title={`Across all companies: ${counts.pass} pass · ${counts.fail} fail · ${counts.unknown} unknown`}>
          <i className="bg-[#3987e5] transition-all" style={{ width: `${(counts.pass / total) * 100}%` }} />
          <i className="bg-[#3a4658] transition-all" style={{ width: `${(counts.fail / total) * 100}%` }} />
          <i className="bg-[#c98500] transition-all" style={{ width: `${(counts.unknown / total) * 100}%` }} />
        </span>
        <ChevronRight size={14} className={`shrink-0 text-[#6b7280] transition-transform ${open ? "rotate-90" : ""}`} />
      </div>

      {open && (
        <div className="pb-3 pl-9 pr-3">
          {metric.unit === "flag" ? (
            <p className="text-xs text-[#9ca3af]">Must be <span className="font-mono">active</span></p>
          ) : Array.isArray(t) ? (
            <div className="flex items-center gap-2.5">
              <span className="text-xs text-[#9ca3af]">between</span>
              <Slider label="Lower bound" value={t[0]} metric={metric} onChange={(v) => onChange({ threshold: [Math.min(v, t[1]), t[1]] })} />
              <Slider label="Upper bound" value={t[1]} metric={metric} onChange={(v) => onChange({ threshold: [t[0], Math.max(v, t[0])] })} />
              <span className="w-28 text-right font-mono text-xs text-[#e5e7eb]">{condText(f, metric.unit)}</span>
            </div>
          ) : t !== null && t !== undefined ? (
            <div className="flex items-center gap-2.5">
              <select value={f.op ?? ">="} aria-label="Operator" onChange={(e) => onChange({ op: e.target.value as Filter["op"] })}
                className="w-12 rounded-md border border-[#3a4658] bg-[#374151] px-1 py-0.5 text-xs text-[#f9fafb]">
                <option value=">=">≥</option>
                <option value="<=">≤</option>
              </select>
              <Slider label="Threshold" value={t} metric={metric} onChange={(v) => onChange({ threshold: v })} />
              <span className="w-24 text-right font-mono text-xs text-[#e5e7eb]">{formatMetric(t, metric.unit)}</span>
            </div>
          ) : (
            <p className="text-xs text-[#9ca3af]">Shown for information only. Switch to HARD or SOFT to set a threshold.</p>
          )}
          <div className="mt-2.5 flex flex-wrap items-center gap-2.5 text-[11.5px] text-[#6b7280]">
            <span className="inline-flex overflow-hidden rounded-[7px] border border-[#3a4658]">
              {(Object.keys(MODES) as Mode[]).map((m) => (
                <button key={m} type="button" title={MODES[m].tip} onClick={() => onMode(m)}
                  className={`px-2 py-0.5 font-mono text-[10.5px] ${m === mode ? MODES[m].style : "text-[#9ca3af]"}`}>
                  {MODES[m].label}
                </button>
              ))}
            </span>
            <span className="font-mono">
              <span className="text-[#10b981]">✓{counts.pass}</span> · <span className="text-[#ef4444]">✗{counts.fail}</span> ·{" "}
              <span className="text-[#f59e0b]">?{counts.unknown}</span>
            </span>
            <span title={`If a company has no data for this metric: ${MISSING[missing]}`}
              className="cursor-help rounded-[5px] border border-[#3a4658] px-1.5 font-mono text-[10.5px]">
              n/a → {missing}
            </span>
            <span className="flex-1" />
            {onReset && <button type="button" onClick={onReset} className={link}>reset</button>}
            <button type="button" onClick={onRemove} className={`${link} hover:text-[#fca5a5]`}>remove</button>
          </div>
        </div>
      )}
    </div>
  );
}
