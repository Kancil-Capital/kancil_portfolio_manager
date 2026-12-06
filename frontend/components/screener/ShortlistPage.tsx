import { useState } from "react";
import { ArrowDown, ArrowUp, Copy, Flag, LayoutGrid, List } from "lucide-react";

import type { CompanyResult } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { CARD, type Editing } from "@/components/screener/FilterList";
import {
  type SortKey, conditionFor, flagsOf, formatMetric, industryColor, memberPathways, passes,
  pathwayColor, sortCompanies, stageOut, toCsv,
} from "@/lib/screener";

const METRIC_COLS: [string, string][] = [
  ["ev_ebitda", "EV/EBITDA"], ["fcf_yield", "FCF yld"], ["roic", "ROIC"], ["revenue_cagr_3y", "Rev CAGR"],
  ["pe", "P/E"], ["momentum_12_1", "Mom."],
];
const TAG: Record<string, string> = { quality: "QUALITY", value: "VALUE", growth: "GROWTH", turnaround: "TURNAROUND" };
type Tab = "short" | "excl" | "all";

export function Avatar({ c, size = 28 }: { c: CompanyResult; size?: number }) {
  return (
    <span title={c.industry ?? undefined} style={{ width: size, height: size, background: industryColor(c.industry) }}
      className="inline-flex shrink-0 items-center justify-center rounded-lg font-mono text-[10.5px] font-semibold text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,.12)]">
      {c.ticker.slice(0, 2)}
    </span>
  );
}

export function PathwayBadges({ c, e }: { c: CompanyResult; e: Editing }) {
  if (!c.shortlisted) {
    const out = stageOut(c);
    return <span className="rounded-[5px] bg-[#ef4444]/10 px-1.5 py-0.5 text-[11px] text-[#fca5a5]">
      {out === 3 ? "No pathway" : `Out at stage ${out}`}</span>;
  }
  return memberPathways(c).map((p) => {
    const color = pathwayColor(p.id, e.config.pathways.findIndex((x) => x.id === p.id));
    return (
      <span key={p.id} title={p.label} className="mr-1 inline-block rounded-[5px] px-1.5 py-0.5 font-mono text-[10.5px] font-medium"
        style={{ color, background: `${color}29` }}>
        {TAG[p.id] ?? p.label.split(" ")[0].slice(0, 8).toUpperCase()}
      </span>
    );
  });
}

export function FlagCount({ c }: { c: CompanyResult }) {
  const n = flagsOf(c).length;
  return n ? <span className="inline-flex items-center gap-1 rounded-[5px] bg-[#f59e0b]/10 px-1.5 py-0.5 font-mono text-[10.5px] text-[#f59e0b]"><Flag size={10} /> {n}</span>
    : <span className="text-[#6b7280]">—</span>;
}

export function ShortlistTable({ e, renderCards }: {
  e: Editing;
  renderCards?: (rows: CompanyResult[]) => React.ReactNode;
}) {
  const [tab, setTab] = useState<Tab>("short");
  const [view, setView] = useState<"table" | "cards">("table");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "pathways", dir: -1 });
  const [copied, setCopied] = useState(false);
  const all = e.run.companies;
  const short = all.filter((c) => c.shortlisted);
  const rows = sortCompanies(tab === "all" ? all : all.filter((c) => c.shortlisted === (tab === "short")), sort.key, sort.dir);
  const maxCap = Math.max(...all.map((c) => c.metrics.market_cap_usd ?? 0), 1);
  const unit = (k: string) => e.metrics[k]?.unit ?? "";
  const tabs: [Tab, string, number][] = [["short", "Shortlist", short.length], ["excl", "Excluded", all.length - short.length], ["all", "All", all.length]];
  const cols: [SortKey, string][] = [["ticker", "Company"], ["market_cap_usd", "Mkt cap"], ...METRIC_COLS, ["pathways", "Pathways"], ["flags", "Flags"]];
  const th = "sticky top-0 z-10 cursor-pointer whitespace-nowrap border-b border-white/[0.08] bg-[#1c2533] px-2.5 py-2 text-[11px] font-medium text-[#9ca3af] hover:text-[#f9fafb]";

  return (
    <div className={CARD}>
      <div className="flex flex-wrap items-center gap-1 border-b border-[#2b3646] px-2.5 py-2">
        {tabs.map(([k, label, n]) => (
          <button key={k} type="button" onClick={() => setTab(k)}
            className={`rounded-lg border px-2.5 py-1 text-[12.5px] ${tab === k ? "border-[#3a4658] bg-[#374151] text-[#f9fafb]" : "border-transparent text-[#9ca3af]"}`}>
            {label} <span className="font-mono">{n}</span>
          </button>
        ))}
        <span className="ml-auto text-[11.5px] text-[#6b7280]">
          {view === "cards" ? "V · Q · G · M = factor percentiles vs the universe" : <>
          <span className="mr-1 rounded bg-[#10b981]/20 px-1.5 font-mono text-[10.5px] text-[#f9fafb]">pass</span>
          <span className="mr-1 rounded bg-[#ef4444]/15 px-1.5 font-mono text-[10.5px] text-[#f9fafb]">fail</span>
          vs the matching pathway condition</>}
        </span>
        {renderCards && (
          <span className="ml-2.5 inline-flex rounded-lg bg-[#111827]/60 p-0.5">
            {([["table", "Table", List], ["cards", "Cards", LayoutGrid]] as const).map(([v, label, Icon]) => (
              <button key={v} type="button" onClick={() => setView(v)}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs ${view === v ? "bg-[#374151] text-[#f9fafb]" : "text-[#9ca3af]"}`}>
                <Icon size={12} /> {label}
              </button>
            ))}
          </span>
        )}
        <button type="button" onClick={() => navigator.clipboard.writeText(toCsv(rows, ["market_cap_usd", ...METRIC_COLS.map(([k]) => k)])).then(() => setCopied(true))}
          className="ml-2 inline-flex items-center gap-1.5 rounded-lg border border-[#3a4658] bg-[#374151] px-2.5 py-1 text-[12.5px] text-[#f9fafb] hover:border-[#3b82f6]">
          <Copy size={13} /> {copied ? "Copied" : "Copy as CSV"}
        </button>
      </div>
      {view === "cards" && renderCards ? renderCards(rows) : (
      <div className="max-h-[calc(100vh-260px)] min-h-[420px] overflow-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              {cols.map(([k, label]) => (
                <th key={k} className={`${th} ${k === "ticker" || k === "pathways" ? "text-left" : "text-right"}`}
                  onClick={() => setSort({ key: k, dir: sort.key === k ? (-sort.dir as 1 | -1) : k === "ticker" ? 1 : -1 })}>
                  {label}
                  {sort.key === k && (sort.dir > 0 ? <ArrowUp size={11} className="ml-0.5 inline" /> : <ArrowDown size={11} className="ml-0.5 inline" />)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr><td colSpan={cols.length} className="py-12 text-center text-sm text-[#6b7280]">
                {tab === "short" ? "No company qualifies through an active pathway. Go back to step 3 and loosen a HARD condition." : "Nothing here."}
              </td></tr>
            )}
            {rows.map((c) => (
              <tr key={c.ticker} onClick={() => e.onSelect?.(c.ticker)} className="cursor-pointer border-b border-white/[0.04] hover:bg-[#3b82f6]/5">
                <td className="px-2.5 py-2">
                  <div className="flex items-center gap-2.5">
                    <Avatar c={c} />
                    <div className="min-w-0">
                      <span className="font-mono font-semibold text-[#f9fafb]">{c.ticker}</span> <span className="text-[#d1d5db]">{c.name}</span>
                      <div className="text-[11px] text-[#6b7280]">{c.industry}</div>
                    </div>
                  </div>
                </td>
                <td className="relative px-2.5 py-2 text-right font-mono">
                  <span className="absolute bottom-[7px] right-2.5 h-[3px] rounded-sm bg-[#3987e5] opacity-55"
                    style={{ width: `${Math.min(100, (Math.sqrt(c.metrics.market_cap_usd ?? 0) / Math.sqrt(maxCap)) * 100) * 0.8}%` }} />
                  <span className="relative">{formatMetric(c.metrics.market_cap_usd, "usd")}</span>
                </td>
                {METRIC_COLS.map(([k]) => {
                  const v = c.metrics[k];
                  const cond = v === null || v === undefined ? null : conditionFor(e.config, k);
                  const ok = cond && passes(v as number, cond.filter);
                  return (
                    <td key={k} className={`px-2.5 py-2 text-right font-mono ${v === null || v === undefined ? "text-[#6b7280]" : "text-[#e5e7eb]"} ${cond ? (ok ? "bg-[#10b981]/[0.08]" : "bg-[#ef4444]/[0.07]") : ""}`}
                      title={cond ? `${ok ? "Passes" : "Fails"} ${cond.pathway.label}` : undefined}>
                      {formatMetric(v, unit(k))}
                    </td>
                  );
                })}
                <td className="px-2.5 py-2"><PathwayBadges c={c} e={e} /></td>
                <td className="px-2.5 py-2 text-right"><FlagCount c={c} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}
    </div>
  );
}
