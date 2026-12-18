import type {
  MetricDefinition,
  ScreenerConfigInput as Config,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { Modal } from "@/components/screener/Modal";
import type { Target } from "@/lib/screenerConfig";

const FACTORS = ["eligibility", "value", "quality", "growth", "turnaround", "momentum"];
const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

// The transparency panel (design doc section 7): read it before tightening a threshold
export function InfoModal({ metric: m, onClose }: { metric: MetricDefinition; onClose: () => void }) {
  const sections: [string, string][] = [
    ["A · Definition", m.definition],
    ["B · Investment philosophy", m.why],
    ["C · Factor association", `${title(m.factor)} ${m.factor === "eligibility" ? "(stage 1–2 gate)" : "(proxy)"}`],
    ["D · Interpretation", m.interpretation],
    ["E · Limitations", m.limitations],
    ["F · Potential false exclusions", m.false_exclusions],
  ];
  return (
    <Modal onClose={onClose} title={m.label}
      subtitle={<>Factor: <b className="text-[#f9fafb]">{title(m.factor)}</b></>}>
      {sections.filter(([, v]) => v).map(([k, v]) => (
        <div key={k} className="border-b border-[#2b3646] py-2.5 last:border-b-0">
          <p className="mb-0.5 text-[11px] font-semibold uppercase tracking-[0.6px] text-[#3b82f6]">{k}</p>
          <p className="text-[13px] leading-relaxed text-[#e5e7eb]">{v}</p>
        </div>
      ))}
      <p className="mt-2 text-[11.5px] text-[#6b7280]">
        Metrics are proxies for factor characteristics, not official MSCI or Barra factor exposures.
      </p>
    </Modal>
  );
}

// Metrics to add: eligibility ones to stages 1-2, factor ones to pathways
export function LibraryModal({ target, config, metrics, onAdd, onClose }: {
  target: Target;
  config: Config;
  metrics: Record<string, MetricDefinition>;
  onAdd: (m: MetricDefinition) => void;
  onClose: () => void;
}) {
  const stage = "stage" in target ? target.stage : null;
  const pathway = "pathway" in target ? config.pathways.find((p) => p.id === target.pathway) : null;
  const used = new Set(
    stage ? config.eligibility.filter((f) => f.stage === stage).map((f) => f.metric)
      : (pathway?.conditions ?? []).map((f) => f.metric),
  );
  const groups = FACTORS
    .filter((g) => (stage ? g === "eligibility" : g !== "eligibility"))
    .map((g) => [g, Object.values(metrics).filter((m) => m.factor === g)] as const)
    .filter(([, ms]) => ms.length);

  return (
    <Modal onClose={onClose} title="Filter library"
      subtitle={pathway ? `Add a condition to ${pathway.label}` : `Add a filter to stage ${stage}`}>
      {groups.map(([g, ms]) => (
        <div key={g} className="mb-2">
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.6px] text-[#3b82f6]">{title(g)}</p>
          {ms.map((m) => (
            <button key={m.key} type="button" disabled={used.has(m.key)} onClick={() => onAdd(m)}
              className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left hover:bg-[#374151] disabled:cursor-default disabled:opacity-45 disabled:hover:bg-transparent">
              <span className="min-w-0 flex-1">
                <b className="text-[13px] font-medium text-[#f9fafb]">{m.label}</b>
                <span className="block text-xs text-[#9ca3af]">{m.definition}</span>
              </span>
              <span className="font-mono text-xs text-[#9ca3af]">{used.has(m.key) ? "added" : "+ add"}</span>
            </button>
          ))}
        </div>
      ))}
      <p className="mt-2 text-[11.5px] text-[#6b7280]">
        New metrics are added once in the backend registry; they then appear here for every stage
        and pathway with no frontend changes.
      </p>
    </Modal>
  );
}
