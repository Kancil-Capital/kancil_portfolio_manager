import { useState } from "react";
import { Info } from "lucide-react";

import { AddButton, CARD, CARD_HEAD, type Editing, FilterList } from "@/components/screener/FilterList";
import { reasons, stageLists } from "@/lib/screener";

const HINTS = {
  1: "HARD filters here are basic hygiene: if the fund can't trade it, nothing else matters. Every filter is still evaluated on all companies.",
  2: "SOFT filters flag short histories instead of removing them, so spin-offs and recent IPOs stay visible. Switch a filter to HARD to exclude instead.",
};
type Tab = "removed" | "flagged" | "kept";

export function StagePage({ stage, e }: { stage: 1 | 2; e: Editing }) {
  const [tab, setTab] = useState<Tab>(stage === 1 ? "removed" : "flagged");
  const filters = e.config.eligibility.filter((f) => f.stage === stage);
  const lists = stageLists(e.run, stage);
  const rows = lists[tab];
  const tabs: [Tab, string][] = [["removed", "Removed"], ["flagged", "Flagged but kept"], ["kept", "Kept"]];

  return (
    <div className="grid items-start gap-3.5 lg:grid-cols-[minmax(420px,520px)_1fr]">
      <div className={CARD}>
        <h3 className={CARD_HEAD}>
          Filters
          <span className="ml-auto text-xs font-normal text-[#6b7280]">
            {filters.filter((f) => f.enabled !== false).length} active · evaluated on all {e.run.companies.length} companies
          </span>
        </h3>
        <div className="px-2.5 pb-2.5 pt-1.5">
          {filters.length === 0 && <p className="px-1 py-2.5 text-xs text-[#6b7280]">No filters. Everything passes this stage.</p>}
          <FilterList filters={filters} prefix="" stage={stage} e={e} />
          {e.onAdd && <AddButton label="Add filter" onClick={() => e.onAdd?.({ stage })} />}
        </div>
      </div>

      <div className={CARD}>
        <h3 className={CARD_HEAD}>
          Effect of this stage
          <span title={HINTS[stage]} className="cursor-help text-[#6b7280]"><Info size={14} /></span>
          <span className="ml-auto text-xs font-normal text-[#6b7280]">
            {lists.input.length} in → {lists.kept.length} out
          </span>
        </h3>
        <div className="flex gap-1 border-b border-[#2b3646] px-2.5 py-2">
          {tabs.map(([key, label]) => (
            <button key={key} type="button" onClick={() => setTab(key)}
              className={`rounded-lg border px-2.5 py-1 text-[12.5px] ${tab === key ? "border-[#3a4658] bg-[#374151] text-[#f9fafb]" : "border-transparent text-[#9ca3af]"}`}>
              {label} <span className="font-mono">{lists[key].length}</span>
            </button>
          ))}
        </div>
        <div className="max-h-[560px] overflow-y-auto px-3.5">
          {rows.length === 0 && (
            <p className="py-4 text-xs text-[#6b7280]">
              {tab === "removed" ? "Nobody is removed here." : tab === "flagged" ? "Nobody is flagged here." : "Nobody passes."}
            </p>
          )}
          {rows.map((c) => {
            const why = tab === "kept" ? c.industry : reasons(lists.resultsOf(c), tab === "removed" ? "exclude" : "flag");
            return (
              <button key={c.ticker} type="button" onClick={() => e.onSelect?.(c.ticker)}
                className="grid w-full grid-cols-[80px_1fr] gap-2 border-b border-[#2b3646] py-[7px] text-left text-[13px] last:border-b-0 hover:bg-[#3b82f6]/5">
                <span className="font-mono font-semibold text-[#f9fafb]">{c.ticker}</span>
                <span className="text-[#e5e7eb]">
                  {c.name}
                  <span className={`block text-xs ${tab === "removed" ? "text-[#fca5a5]" : tab === "flagged" ? "text-[#fcd34d]" : "text-[#9ca3af]"}`}>
                    {why}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
