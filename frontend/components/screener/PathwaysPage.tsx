import { useState } from "react";
import { AlertTriangle, Info, Plus } from "lucide-react";

import { AddButton, CARD, CARD_HEAD, type Editing, FilterList } from "@/components/screener/FilterList";
import { NewPathwayModal } from "@/components/screener/NewPathwayModal";
import { memberPathways, nearMisses, pathwayColor, pathwayMembers } from "@/lib/screener";
import { removePathway, updatePathway } from "@/lib/screenerConfig";

export function PathwaysPage({ e }: { e: Editing }) {
  const pathways = e.config.pathways;
  const [selected, setSelected] = useState(pathways.find((p) => p.id === "value")?.id ?? pathways[0]?.id);
  const [creating, setCreating] = useState(false);
  const p = pathways.find((x) => x.id === selected) ?? pathways[0];
  const color = (id: string) => pathwayColor(id, pathways.findIndex((x) => x.id === id));
  const active = pathways.filter((x) => x.enabled !== false);
  const eligible = e.run.companies.filter((c) => c.eligible).length;
  const shortlisted = e.run.companies.filter((c) => c.shortlisted).length;
  const misses = nearMisses(e.run);
  const hasHard = p?.conditions.some((c) => c.mode === "hard" && c.enabled !== false);

  return (
    <div className="grid items-start gap-3.5 lg:grid-cols-[minmax(420px,560px)_1fr]">
      {creating && (
        <NewPathwayModal config={e.config} metrics={e.metrics} onClose={() => setCreating(false)}
          onCreate={(next, id) => {
            e.setConfig(next);
            setSelected(id);
            setCreating(false);
          }} />
      )}
      <div>
        <p className="rounded-lg border border-[#2b3646] bg-[#111827] px-2.5 py-2 font-mono text-[11.5px] leading-relaxed text-[#9ca3af]">
          Shortlist = Eligible ∩ ({active.length ? active.map((x, i) => (
            <span key={x.id}>{i > 0 && " ∪ "}<span style={{ color: color(x.id) }}>{x.label.split(" ")[0]}</span></span>
          )) : "nothing"})
          <span title="AND within a pathway, OR across pathways. Only HARD conditions decide membership; SOFT ones add flags."
            className="ml-1.5 inline-flex cursor-help align-middle text-[#6b7280]"><Info size={13} /></span>
        </p>

        <div className="my-3 grid grid-cols-2 gap-2.5">
          {pathways.map((x) => {
            const c = color(x.id);
            const on = x.enabled !== false;
            return (
              <div key={x.id} role="button" tabIndex={0} onClick={() => setSelected(x.id)}
                onKeyDown={(ev) => ev.key === "Enter" && setSelected(x.id)}
                className={`cursor-pointer rounded-[14px] px-3.5 pb-3 pt-3 transition-transform hover:-translate-y-0.5 ${on ? "" : "opacity-50 saturate-[.3]"}`}
                style={{
                  background: `linear-gradient(155deg, ${c}33 0%, #1c2533 72%)`,
                  boxShadow: x.id === p?.id ? `inset 0 0 0 2px ${c}, 0 14px 30px -18px ${c}` : `inset 0 0 0 1px ${c}38`,
                }}>
                <div className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: c }} />
                  <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-[#f9fafb]">{x.label}</span>
                  <label title="Include this pathway" onClick={(ev) => ev.stopPropagation()} className="relative inline-block h-4 w-7 shrink-0">
                    <input type="checkbox" checked={on} className="peer absolute h-0 w-0 opacity-0" aria-label={`Include ${x.label}`}
                      onChange={(ev) => e.setConfig(updatePathway(e.config, x.id, { enabled: ev.target.checked }))} />
                    <span className="absolute inset-0 rounded-full bg-[#3a4658] transition-colors after:absolute after:left-0.5 after:top-0.5 after:h-3 after:w-3 after:rounded-full after:bg-white after:transition-transform peer-checked:after:translate-x-3"
                      style={on ? { background: c } : undefined} />
                  </label>
                </div>
                <p className="mt-2.5 font-mono text-[32px] font-medium leading-none text-[#f9fafb]">{on ? pathwayMembers(e.run, x.id).length : "–"}</p>
                <p className="mt-1 text-[11px] text-[#9ca3af]">{on ? "companies qualify" : "pathway off"}</p>
                <p className="mt-2 line-clamp-2 text-[11.5px] leading-snug text-[#9ca3af]">{x.thesis || <i>No thesis yet</i>}</p>
              </div>
            );
          })}
          <button type="button" onClick={() => setCreating(true)}
            className="flex min-h-[120px] items-center justify-center gap-1.5 rounded-[14px] border border-dashed border-[#3a4658] text-[13px] text-[#9ca3af] hover:border-[#3b82f6] hover:text-[#f9fafb]">
            <Plus size={14} /> New pathway
          </button>
        </div>

        {p && (
          <div className={CARD} style={{ boxShadow: `inset 3px 0 0 ${color(p.id)}` }}>
            <h3 className={CARD_HEAD}>
              <span className="h-2 w-2 rounded-full" style={{ background: color(p.id) }} />{p.label}
              <span className="ml-auto text-xs font-normal text-[#6b7280]">
                {p.conditions.filter((c) => c.enabled !== false).length} conditions · click one to edit
              </span>
            </h3>
            <div className="px-2.5 pb-2.5">
              <p className="px-1 pb-1 pt-2 text-xs leading-relaxed text-[#9ca3af]">
                <b className="font-medium text-[#f9fafb]">Thesis:</b> {p.thesis || <i>No thesis written yet.</i>}
              </p>
              {p.risk && <p className="flex items-center gap-1.5 px-1 pb-1.5 text-[11.5px] text-[#fcd34d]"><AlertTriangle size={12} /> {p.risk}</p>}
              {!hasHard && p.enabled !== false && (
                <p className="mx-1 my-1.5 rounded-lg bg-[#f59e0b]/10 px-2.5 py-1.5 text-xs text-[#fcd34d]">
                  No HARD condition yet, so this pathway shortlists nobody. Add a condition and set it to HARD.
                </p>
              )}
              <FilterList filters={p.conditions} prefix={`${p.id}.`} stage={3} e={e} />
              {e.onAdd && <AddButton label="Add condition" onClick={() => e.onAdd?.({ pathway: p.id })} />}
              {!e.defaults.pathways.some((d) => d.id === p.id) && (
                <button type="button" onClick={() => e.setConfig(removePathway(e.config, p.id))}
                  className="mt-2 w-full rounded-[9px] border border-dashed border-[#3a4658] p-2 text-[12.5px] text-[#9ca3af] hover:border-[#ef4444] hover:text-[#fca5a5]">
                  Delete pathway
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="flex flex-col gap-3">
        <div className={CARD}>
          <h3 className={CARD_HEAD}>
            Who qualifies
            <span title="Superscript = number of pathways a company qualifies through. Click a ticker for its full breakdown."
              className="cursor-help text-[#6b7280]"><Info size={14} /></span>
            <span className="ml-auto text-xs font-normal text-[#6b7280]">{eligible} eligible → {shortlisted} shortlisted</span>
          </h3>
          <div className="px-3.5 pb-1">
            {active.length === 0 && <p className="py-3 text-xs text-[#6b7280]">All pathways are off.</p>}
            {active.map((x) => {
              const members = pathwayMembers(e.run, x.id);
              return (
                <div key={x.id} className="border-b border-dashed border-[#2b3646] py-2 last:border-b-0">
                  <p className="mb-1.5 flex items-center gap-2 text-[13px] font-medium text-[#f9fafb]">
                    <span className="h-2 w-2 rounded-full" style={{ background: color(x.id) }} />{x.label}
                    <span className="ml-auto font-mono text-[#9ca3af]">{members.length}</span>
                  </p>
                  {members.length === 0 && <p className="text-xs text-[#6b7280]">None qualify with current settings.</p>}
                  {members.map((c) => {
                    const n = memberPathways(c).length;
                    return (
                      <button key={c.ticker} type="button" onClick={() => e.onSelect?.(c.ticker)}
                        className="mb-1.5 mr-1.5 inline-block rounded-md border border-transparent bg-[#374151] px-2 py-0.5 font-mono text-[11.5px] text-[#f9fafb] hover:border-[#3b82f6]">
                        {c.ticker}{n > 1 && <sup className="ml-0.5 text-[#3b82f6]">{n}</sup>}
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>

        <div className={CARD}>
          <h3 className={CARD_HEAD}>Near misses<span className="ml-auto text-xs font-normal text-[#6b7280]">Eligible, but no pathway</span></h3>
          <div className="max-h-[420px] overflow-y-auto px-3.5">
            {misses.length === 0 && <p className="py-3 text-xs text-[#6b7280]">No near misses.</p>}
            {misses.slice(0, 12).map((m) => (
              <button key={m.company.ticker} type="button" onClick={() => e.onSelect?.(m.company.ticker)}
                className="grid w-full grid-cols-[80px_1fr] gap-2 border-b border-[#2b3646] py-[7px] text-left text-[13px] last:border-b-0 hover:bg-[#3b82f6]/5">
                <span className="font-mono font-semibold text-[#f9fafb]">{m.company.ticker}</span>
                <span className="text-[#e5e7eb]">{m.company.name}
                  <span className="block text-xs text-[#9ca3af]">
                    Closest: <b className="font-medium" style={{ color: color(m.pathway.id) }}>{m.pathway.label}</b> — {m.reasons}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
