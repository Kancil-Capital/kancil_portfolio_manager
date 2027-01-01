"use client";

import { useCallback, useEffect, useState } from "react";

import { useScreener } from "@/hooks/useScreener";
import { CompanyDrawer } from "@/components/screener/CompanyDrawer";
import { InfoModal, LibraryModal } from "@/components/screener/MetricModals";
import { ConfigModal } from "@/components/screener/Modal";
import { type Editing } from "@/components/screener/FilterList";
import { PathwaysPage } from "@/components/screener/PathwaysPage";
import { CompanyCards, FlowCard, SummaryChips } from "@/components/screener/ShortlistExtras";
import { ShortlistTable } from "@/components/screener/ShortlistPage";
import { StagePage } from "@/components/screener/StagePage";
import { ScreenerControls, StepHeading, StepNav } from "@/components/screener/StepChrome";
import { StepBar } from "@/components/screener/StepBar";
import { STEPS, type StepKey, isStep } from "@/lib/screener";
import { type Target, addFilter } from "@/lib/screenerConfig";

// The step lives in the URL hash (#pathways), so a step can be linked and Back works
function useStep(): [StepKey, (key: StepKey) => void] {
  const [step, setStep] = useState<StepKey>("investability");
  useEffect(() => {
    const read = () => {
      const hash = window.location.hash.slice(1);
      setStep(isStep(hash) ? hash : "investability");
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);
  const go = useCallback((key: StepKey) => {
    window.location.hash = key;
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, []);
  return [step, go];
}

export default function ScreenerPage() {
  const screener = useScreener();
  const [step, go] = useStep();
  const [showConfig, setShowConfig] = useState(false);
  const [info, setInfo] = useState<string | null>(null);
  const [library, setLibrary] = useState<Target | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const { run, config, defaults } = screener;
  const editing: Editing | null = run && config && defaults
    ? { run, config, defaults, metrics: screener.metrics, setConfig: screener.setConfig,
        onInfo: setInfo, onAdd: setLibrary, onSelect: setSelected }
    : null;

  // ← → move between steps, except while typing, sliding or in a dialog
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      const tag = (document.activeElement as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
      if (document.querySelector('[role="dialog"]')) return;
      const next = STEPS[STEPS.findIndex((s) => s.key === step) + (e.key === "ArrowRight" ? 1 : -1)];
      if (next) {
        e.preventDefault();
        go(next.key);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [step, go]);

  return (
    <div className="flex flex-col gap-3.5 animate-fade-up">
      <div className="flex items-baseline justify-between">
        <h1 className="text-xl font-semibold text-[#f9fafb]">Screener</h1>
        {run && (
          <p className="text-[13px] text-[#9ca3af]">
            {run.cycle} theme from the CIO: <b className="text-[#f9fafb]">{run.theme}</b>
          </p>
        )}
      </div>
      {screener.error ? (
        <p className="text-sm text-[#ef4444]">Couldn&apos;t load the screen. {String(screener.error)}</p>
      ) : !run || !editing ? (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-[104px] animate-pulse rounded-xl bg-[#374151]" />
          ))}
        </div>
      ) : run.companies.length === 0 ? (
        <p className="py-16 text-center text-sm text-[#6b7280]">
          No universe for {run.cycle} yet. An admin needs to build this cycle&apos;s universe.
        </p>
      ) : (
        <>
          <ScreenerControls run={run} edited={screener.edited} running={screener.running} error={screener.runError}
            onReset={screener.reset} onViewConfig={() => setShowConfig(true)} />
          <StepBar run={run} step={step} onSelect={go} />
          <StepHeading step={step} />
          {step === "investability" && <StagePage stage={1} e={editing} />}
          {step === "history" && <StagePage stage={2} e={editing} />}
          {step === "pathways" && <PathwaysPage e={editing} />}
          {step === "shortlist" && (
            <>
              <FlowCard e={editing} />
              <SummaryChips e={editing} />
              <ShortlistTable e={editing} renderCards={(rows) => <CompanyCards e={editing} rows={rows} />} />
            </>
          )}
          <StepNav step={step} onGo={go} />
          {selected && run.companies.some((c) => c.ticker === selected) && (
            <CompanyDrawer c={run.companies.find((c) => c.ticker === selected)!} e={editing}
              onClose={() => setSelected(null)} />
          )}
          {info && screener.metrics[info] && (
            <InfoModal metric={screener.metrics[info]} onClose={() => setInfo(null)} />
          )}
          {library && (
            <LibraryModal target={library} config={editing.config} metrics={screener.metrics}
              onClose={() => setLibrary(null)}
              onAdd={(m) => {
                editing.setConfig(addFilter(editing.config, library, m));
                setLibrary(null);
              }} />
          )}
          {showConfig && screener.config && (
            <ConfigModal config={screener.config} onClose={() => setShowConfig(false)} />
          )}
        </>
      )}
    </div>
  );
}
