import { Plus } from "lucide-react";

import type {
  Filter,
  MetricDefinition,
  ScreenerConfigInput as Config,
  ScreenerRun,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { FilterRow } from "@/components/screener/FilterRow";
import { countFilter } from "@/lib/screener";
import { findFilter, modePatch, removeFilter, resetFilter, updateFilter } from "@/lib/screenerConfig";

export const CARD = "overflow-hidden rounded-xl border border-[#2b3646] bg-[#1f2937]";
export const CARD_HEAD = "flex items-center gap-2 border-b border-[#2b3646] px-3.5 py-2.5 text-[13px] font-semibold text-[#f9fafb]";

export interface Editing {
  run: ScreenerRun;
  config: Config;
  defaults: Config;
  metrics: Record<string, MetricDefinition>;
  setConfig: (c: Config) => void;
  // Optional: the inspector, filter library and company drawer plug in here
  onInfo?: (metric: string) => void;
  onAdd?: (target: { stage: 1 | 2 } | { pathway: string }) => void;
  onSelect?: (ticker: string) => void;
}

// Rows for a list of filters; ids are "market_cap" for stages, "value.fcf_yield" for pathways
export function FilterList({ filters, prefix, stage, e }: {
  filters: Filter[];
  prefix: string;
  stage: 1 | 2 | 3;
  e: Editing;
}) {
  return filters.map((f) => {
    const id = prefix + f.id;
    const metric = e.metrics[f.metric];
    if (!metric) return null;
    const isNew = !findFilter(e.defaults, id);
    return (
      <FilterRow key={id} filter={f} metric={metric} counts={countFilter(e.run, id)} isNew={isNew}
        onChange={(patch) => e.setConfig(updateFilter(e.config, id, patch))}
        onMode={(mode) => e.setConfig(updateFilter(e.config, id, modePatch(f, mode, metric, stage)))}
        onReset={isNew ? undefined : () => e.setConfig(resetFilter(e.config, e.defaults, id))}
        onRemove={() => e.setConfig(removeFilter(e.config, id))}
        onInfo={e.onInfo && (() => e.onInfo?.(f.metric))} />
    );
  });
}

export function AddButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick}
      className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-[9px] border border-dashed border-[#3a4658] p-2 text-[12.5px] text-[#9ca3af] hover:border-[#3b82f6] hover:text-[#f9fafb]">
      <Plus size={13} /> {label}
    </button>
  );
}
