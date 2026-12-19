import { ArrowLeft, ArrowRight, Code, RotateCcw } from "lucide-react";

import type { ScreenerRun } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { formatDate } from "@/lib/formatters";
import { STEPS, type StepKey, regionLabel } from "@/lib/screener";

const BTN = "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[12.5px] transition-colors";

// Universe and sector come from the CIO's theme in the YAML config, so they are shown, not chosen
export function ScreenerControls({ run, edited, running, error, onReset, onViewConfig }: {
  run: ScreenerRun;
  edited: boolean;
  running: boolean;
  error: string | null; // the latest edit was rejected; the steps still show the last good run
  onReset: () => void;
  onViewConfig: () => void;
}) {
  const field = "rounded-lg border border-[#3a4658] bg-[#374151] px-2.5 py-1.5 text-[12.5px] text-[#f9fafb]";
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-[#2b3646] bg-[#1f2937] px-3.5 py-2.5">
      <span className="text-xs text-[#9ca3af]">Universe</span>
      <span className={field}>{run.regions.map(regionLabel).join(" + ")}</span>
      <span className="ml-2 text-xs text-[#9ca3af]">Sector</span>
      <span className={field}>{run.sectors.join(", ")}</span>
      {error && (
        <span role="alert" className="ml-auto text-[11.5px] text-[#fca5a5]">
          Couldn&apos;t apply this change: {error}
        </span>
      )}
      <span className={`${error ? "" : "ml-auto "}text-[11.5px] text-[#6b7280]`}>
        {running ? "Updating…" : edited ? "Edited on this page · not saved" : `Cycle ${run.cycle} defaults`}
        {run.scraped_at && ` · data scraped ${formatDate(run.scraped_at)}`}
      </span>
      <button type="button" onClick={onViewConfig}
        className={`${BTN} border-[#3a4658] bg-[#374151] text-[#f9fafb] hover:border-[#3b82f6]`}>
        <Code size={13} /> View config
      </button>
      <button type="button" onClick={onReset} disabled={!edited && !error}
        className={`${BTN} border-[#3a4658] bg-[#374151] text-[#f9fafb] hover:border-[#3b82f6] disabled:opacity-40`}>
        <RotateCcw size={13} /> Reset
      </button>
    </div>
  );
}

export function StepHeading({ step }: { step: StepKey }) {
  const s = STEPS.find((x) => x.key === step)!;
  return (
    <div className="relative py-1 pl-4">
      <span className="absolute bottom-1.5 left-0 top-1.5 w-[3px] rounded" style={{ background: s.color }} />
      <p className="font-mono text-[11px] uppercase tracking-[0.8px]" style={{ color: s.color }}>
        Step {s.n} of 4
      </p>
      <h2 className="mt-0.5 text-[28px] font-bold tracking-tight text-[#f9fafb]">{s.label}</h2>
      <p className="text-[15px] text-[#d1d5db]">{s.question}</p>
      <p className="mt-1 max-w-3xl text-[13px] text-[#9ca3af]">{s.description}</p>
    </div>
  );
}

export function StepNav({ step, onGo }: { step: StepKey; onGo: (key: StepKey) => void }) {
  const i = STEPS.findIndex((s) => s.key === step);
  const prev = STEPS[i - 1];
  const next = STEPS[i + 1];
  const kbd = "rounded border border-b-2 border-[#3a4658] px-1.5 font-mono text-[10.5px] text-[#9ca3af]";
  return (
    <div className="relative mt-1 flex items-center justify-between">
      {prev ? (
        <button type="button" onClick={() => onGo(prev.key)}
          className={`${BTN} border-[#3a4658] text-[#f9fafb] hover:border-[#3b82f6]`}>
          <ArrowLeft size={13} /> {prev.label}
        </button>
      ) : <span />}
      <span className="absolute left-1/2 -translate-x-1/2 text-[11.5px] text-[#6b7280]">
        Tip: use <span className={kbd}>←</span> <span className={kbd}>→</span> to move between steps
      </span>
      {next && (
        <button type="button" onClick={() => onGo(next.key)}
          className={`${BTN} border-[#3b82f6] bg-[#3b82f6] font-medium text-white hover:brightness-110`}>
          Next: {next.label} <ArrowRight size={13} />
        </button>
      )}
    </div>
  );
}
