import { useEffect } from "react";
import Link from "next/link";
import { ArrowUpRight, Flag, Info, X } from "lucide-react";

import type { CompanyResult, FilterResult } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import type { Editing } from "@/components/screener/FilterList";
import { useMe } from "@/hooks/useMe";
import { hasPermission } from "@/lib/access";
import { useGetTrackedSymbols } from "@/lib/generated/tickers/tickers";
import { ProfileBars } from "@/components/screener/ShortlistExtras";
import { Avatar } from "@/components/screener/ShortlistPage";
import {
  flagsOf, formatCondition, formatMetric, memberPathways, pathwayColor, pathwayVerdict, reasons,
  regionLabel, researchAccess, stageOut,
} from "@/lib/screener";

const OUTCOME: Record<string, string> = {
  PASS: "bg-[#10b981]/15 text-[#10b981]", FAIL: "bg-[#ef4444]/15 text-[#fca5a5]",
  UNKNOWN: "bg-[#f59e0b]/15 text-[#f59e0b]", INFO: "bg-[#9ca3af]/15 text-[#d1d5db]",
};
const KPIS = [["Mkt cap", "market_cap_usd"], ["EV/EBITDA", "ev_ebitda"], ["FCF yield", "fcf_yield"], ["ROIC", "roic"]];

function Section({ title, children }: { title: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="mt-3.5">
      <h4 className="mb-1.5 flex items-center gap-2 text-[11.5px] font-semibold uppercase tracking-[0.6px] text-[#9ca3af]">{title}</h4>
      {children}
    </section>
  );
}

function Results({ results, e }: { results: FilterResult[]; e: Editing }) {
  if (!results.length) return <p className="text-xs text-[#6b7280]">No conditions.</p>;
  return results.map((r) => {
    const unit = e.metrics[r.metric]?.unit ?? "";
    return (
      <div key={r.filter_id} className={`grid grid-cols-[1fr_auto_auto_62px] items-center gap-x-2.5 border-b border-[#2b3646] py-1.5 text-[12.5px] ${r.enabled === false ? "opacity-40" : ""}`}>
        <span className="text-[#e5e7eb]">{r.label}{r.enabled === false && <span className="text-[#6b7280]"> (off)</span>}</span>
        <span className="font-mono text-[#f9fafb]">{formatMetric(r.value, unit)} <span className="text-[#6b7280]">{formatCondition(r, unit)}</span></span>
        <span className="text-[10.5px] text-[#6b7280]">{r.mode.toUpperCase()}</span>
        <span className={`rounded-[5px] px-1.5 py-0.5 text-center font-mono text-[10.5px] ${OUTCOME[r.outcome]}`}>{r.outcome}</span>
        <span className="col-span-full -mt-0.5 text-[11.5px] text-[#6b7280]">{r.reason}</span>
      </div>
    );
  });
}

export function CompanyDrawer({ c, e, onClose }: { c: CompanyResult; e: Editing; onClose: () => void }) {
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => ev.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const color = (id: string) => pathwayColor(id, e.config.pathways.findIndex((p) => p.id === id));
  const { me } = useMe();
  const { data: symbols } = useGetTrackedSymbols();
  const research = researchAccess(c.ticker, symbols?.status === 200 ? symbols.data : undefined,
    hasPermission(me, "tickers.create"));
  const flags = flagsOf(c);
  const out = stageOut(c);

  return (
    <div className="fixed inset-0 z-50 bg-black/45" onClick={onClose}>
      <aside role="dialog" aria-label={`${c.ticker} screening breakdown`} onClick={(ev) => ev.stopPropagation()}
        className="absolute right-0 top-0 flex h-full w-[min(560px,100vw)] flex-col border-l border-[#3a4658] bg-[#1f2937]">
        <div className="border-b border-[#2b3646] px-5 py-4">
          <div className="flex items-center gap-3">
            <Avatar c={c} size={38} />
            <div className="min-w-0 flex-1">
              <p className="text-base font-semibold text-[#f9fafb]"><span className="font-mono">{c.ticker}</span> · {c.name}</p>
              <p className="text-xs text-[#9ca3af]">{[c.industry, regionLabel(c.region), c.exchange].filter(Boolean).join(" · ")}</p>
            </div>
            <button type="button" onClick={onClose} aria-label="Close" className="text-[#9ca3af] hover:text-[#f9fafb]"><X size={16} /></button>
          </div>
          <div className="mt-3 grid grid-cols-4 gap-2">
            {KPIS.map(([label, key]) => (
              <div key={key} className="rounded-[9px] border border-[#2b3646] bg-[#111827] px-2 py-1.5">
                <span className="block text-[10.5px] uppercase tracking-[0.5px] text-[#9ca3af]">{label}</span>
                <b className="font-mono text-sm font-medium text-[#f9fafb]">{formatMetric(c.metrics[key], e.metrics[key]?.unit ?? "")}</b>
              </div>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-5 pb-8">
          {c.shortlisted ? (
            <div className="mt-3 rounded-[10px] border border-[#10b981]/30 bg-[#10b981]/10 px-3 py-2.5 text-[13px] leading-relaxed text-[#e5e7eb]">
              <b>Shortlisted</b> through {memberPathways(c).map((p) => (
                <span key={p.id} className="mr-1 rounded-[5px] px-1.5 py-0.5 font-mono text-[10.5px]" style={{ color: color(p.id), background: `${color(p.id)}29` }}>{p.label}</span>
              ))}
              {flags.length > 0 && (
                <span className="mt-1 block text-[#f59e0b]"><Flag size={11} className="inline" /> {flags.length} flag{flags.length > 1 ? "s" : ""}:{" "}
                  <span className="text-[#e5e7eb]">{flags.map((f) => `${f.label} ${f.outcome === "UNKNOWN" ? "unknown" : "fails"}`).join(", ")}</span></span>
              )}
            </div>
          ) : (
            <div className="mt-3 rounded-[10px] border border-[#ef4444]/30 bg-[#ef4444]/[0.08] px-3 py-2.5 text-[13px] leading-relaxed text-[#e5e7eb]">
              <b>Excluded at stage {out}</b> — {out === 3 ? "it doesn't meet every HARD condition in any active pathway."
                : reasons(out === 1 ? c.stage1 : c.stage2, "exclude")}
            </div>
          )}

          <Section title={<>Factor profile<span title="Percentile against the cycle's universe (50 = median, marked). Higher = more of that characteristic."
            className="cursor-help normal-case text-[#6b7280]"><Info size={13} /></span></>}>
            <ProfileBars e={e} c={c} />
          </Section>
          <Section title="Stage 1 · Market investability"><Results results={c.stage1} e={e} /></Section>
          <Section title="Stage 2 · Historical eligibility"><Results results={c.stage2} e={e} /></Section>
          <Section title="Stage 3 · Pathways">
            <p className="text-xs text-[#6b7280]">Every condition is evaluated even for excluded companies, so you can see what would happen if a gate changed.</p>
          </Section>
          {c.pathways.map((p) => (
            <Section key={p.id} title={<><span className="h-2 w-2 rounded-full" style={{ background: color(p.id) }} />{p.label} — {pathwayVerdict(c, p.status)}</>}>
              <Results results={p.results} e={e} />
            </Section>
          ))}
          <Section title="Also shown (descriptive)">
            <p className="font-mono text-xs text-[#9ca3af]">
              P/E {formatMetric(c.metrics.pe, "x")} · P/B {formatMetric(c.metrics.pb, "x")} · Momentum {formatMetric(c.metrics.momentum_12_1, "num")}
            </p>
          </Section>
          {research.open && (
            <Link href={`/research/${encodeURIComponent(c.ticker)}`}
              className="mt-5 inline-flex items-center gap-1.5 rounded-lg border border-[#3b82f6] bg-[#3b82f6] px-2.5 py-1.5 text-[12.5px] font-medium text-white hover:brightness-110">
              {research.label} <ArrowUpRight size={13} />
            </Link>
          )}
          {research.note && <p className="mt-1.5 text-[11px] text-[#6b7280]">{research.note}</p>}
        </div>
      </aside>
    </div>
  );
}
