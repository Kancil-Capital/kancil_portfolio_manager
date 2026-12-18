import { useState } from "react";

import type {
  MetricDefinition,
  ScreenerConfigInput as Config,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { Modal } from "@/components/screener/Modal";
import { addFilter, addPathway, updateFilter } from "@/lib/screenerConfig";

// Starting points; every condition is HARD so the pathway shortlists from the start
const TEMPLATES: Record<string, { label: string; thesis: string; risk: string; conditions: [string, ">=" | "<=", number][] }> = {
  garp: { label: "Growth at a reasonable price", thesis: "Growth that the market is not yet paying a premium for.",
    risk: "Growth slows and the multiple was cheap for a reason.",
    conditions: [["revenue_cagr_3y", ">=", 0.08], ["ev_ebitda", "<=", 7]] },
  momentum: { label: "Quality momentum", thesis: "Profitable companies with strong, steady price trends keep outperforming.",
    risk: "Sharp reversals at market turning points.",
    conditions: [["momentum_12_1", ">=", 0.5], ["roic", ">=", 0.1]] },
  cash: { label: "Cash generators", thesis: "Producers with high free cash flow and covered debt can keep paying through the cycle.",
    risk: "Cash flow falls with commodity prices.",
    conditions: [["fcf_yield", ">=", 0.08], ["interest_cover", ">=", 5]] },
};

export function NewPathwayModal({ config, metrics, onCreate, onClose }: {
  config: Config;
  metrics: Record<string, MetricDefinition>;
  onCreate: (config: Config, id: string) => void;
  onClose: () => void;
}) {
  const [form, setForm] = useState({ label: "", thesis: "", risk: "", template: "" });
  const input = "w-full rounded-lg border border-[#3a4658] bg-[#111827] px-2.5 py-1.5 text-[13px] text-[#f9fafb]";
  const field = (key: "label" | "thesis" | "risk", label: string, placeholder: string, rows = 0) => (
    <label className="block border-b border-[#2b3646] py-2.5">
      <span className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.6px] text-[#3b82f6]">{label}</span>
      {rows ? (
        <textarea rows={rows} className={input} placeholder={placeholder} value={form[key]}
          onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
      ) : (
        <input className={input} placeholder={placeholder} maxLength={key === "label" ? 40 : undefined} value={form[key]}
          onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
      )}
    </label>
  );

  function create() {
    const t = TEMPLATES[form.template];
    let next = addPathway(config, form.label.trim() || "Custom pathway", form.thesis.trim());
    const id = next.pathways[next.pathways.length - 1].id;
    next = { ...next, pathways: next.pathways.map((p) => (p.id === id ? { ...p, risk: form.risk.trim() } : p)) };
    for (const [metric, op, threshold] of t?.conditions ?? []) {
      if (!metrics[metric]) continue;
      next = addFilter(next, { pathway: id }, metrics[metric]);
      next = updateFilter(next, `${id}.${metric}`, { op, threshold, mode: "hard", missing: "exclude" });
    }
    onCreate(next, id);
  }

  return (
    <Modal onClose={onClose} title="New pathway" subtitle="Every pathway should state a testable investment hypothesis.">
      {field("label", "Name", "e.g. Energy income")}
      {field("thesis", "Thesis: what are you betting on?", "e.g. Cash-generative producers can sustain high payouts.", 2)}
      {field("risk", "Main risk", "e.g. Payouts are cut when oil prices fall.")}
      <label className="block py-2.5">
        <span className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.6px] text-[#3b82f6]">Starting template</span>
        <select className={input} value={form.template} onChange={(e) => {
          const t = TEMPLATES[e.target.value];
          setForm(t ? { label: t.label, thesis: t.thesis, risk: t.risk, template: e.target.value } : { ...form, template: "" });
        }}>
          <option value="">Empty: I&apos;ll add conditions</option>
          {Object.entries(TEMPLATES).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}
        </select>
      </label>
      <div className="flex justify-end gap-2 pt-2">
        <button type="button" onClick={onClose}
          className="rounded-lg border border-[#3a4658] px-2.5 py-1.5 text-[12.5px] text-[#f9fafb] hover:border-[#3b82f6]">Cancel</button>
        <button type="button" onClick={create}
          className="rounded-lg border border-[#3b82f6] bg-[#3b82f6] px-2.5 py-1.5 text-[12.5px] font-medium text-white hover:brightness-110">Create pathway</button>
      </div>
    </Modal>
  );
}
