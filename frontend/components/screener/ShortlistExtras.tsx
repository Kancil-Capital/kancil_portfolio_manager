import type { CompanyResult } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { Avatar, FlagCount, PathwayBadges } from "@/components/screener/ShortlistPage";
import { CARD, CARD_HEAD, type Editing } from "@/components/screener/FilterList";
import { factorScores, flowColumns, formatMetric, memberPathways, pathwayColor } from "@/lib/screener";

const X = [0, 220, 440, 660, 880];
const NODE_W = 10;
const GAP = 14;

// Every column flows out of the "kept" node of the column before it; a stage that
// kept nobody has no such node, and nothing flows on from it
export function FlowCard({ e }: { e: Editing }) {
  const labelOf = (id: string): [string, string] => {
    const i = e.config.pathways.findIndex((p) => p.id === id);
    return [e.config.pathways[i]?.label ?? id, pathwayColor(id, i)];
  };
  const cols = flowColumns(e.run, labelOf);
  const k = 190 / Math.max(e.run.companies.length, 1);
  const nodes = cols.map((col, ci) => {
    let y = 10;
    return col.map((n) => {
      const placed = { ...n, x: X[ci], y, h: Math.max(2, n.n * k) };
      y += placed.h + GAP;
      return placed;
    });
  });
  const links = nodes.slice(1).flatMap((col, ci) => {
    const src = nodes[ci].find((n) => !n.dropped);
    if (!src) return [];
    let out = 0;
    return col.map((t) => {
      const h = t.n * k, y0 = src.y + out, x0 = src.x + NODE_W, x1 = t.x, xm = (x0 + x1) / 2;
      out += h;
      return { key: `${src.id}-${t.id}`, color: t.color, title: `${src.label} → ${t.label}: ${t.n}`,
        d: `M${x0},${y0} C${xm},${y0} ${xm},${t.y} ${x1},${t.y} L${x1},${t.y + h} C${xm},${t.y + h} ${xm},${y0 + h} ${x0},${y0 + h} Z` };
    });
  });
  const height = Math.max(...nodes.flat().map((n) => n.y + n.h)) + 10;

  return (
    <div className={CARD}>
      <h3 className={CARD_HEAD}>
        How the {e.run.companies.length} companies flow through the screen
        <span className="ml-auto text-xs font-normal text-[#6b7280]">hover a band for detail</span>
      </h3>
      <svg viewBox={`0 0 1160 ${height}`} className="block h-auto w-full px-4 pb-1.5 pt-3" role="img"
        aria-label={`Flow of ${e.run.companies.length} companies through the screening stages`}>
        {links.map((l) => (
          <path key={l.key} d={l.d} fill={l.color} className="opacity-[.28] transition-opacity hover:opacity-60"><title>{l.title}</title></path>
        ))}
        {nodes.flat().map((n) => (
          <g key={n.id}>
            <rect x={n.x} y={n.y} width={NODE_W} height={n.h} rx={2} fill={n.color}><title>{`${n.label}: ${n.n}`}</title></rect>
            <text x={n.x + NODE_W + 7} y={n.y + Math.min(n.h / 2, 13) + 4} fontSize={11.5}
              fill={n.dropped ? "#9ca3af" : "#e5e7eb"} fontWeight={n.dropped ? 400 : 500}>
              {n.label}<tspan fill="#9ca3af" fontFamily="var(--font-mono)" fontWeight={400}> · {n.n}</tspan>
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}

export function SummaryChips({ e }: { e: Editing }) {
  const short = e.run.companies.filter((c) => c.shortlisted);
  const industries = Object.entries(short.reduce<Record<string, number>>((acc, c) => {
    acc[c.industry ?? "Unknown"] = (acc[c.industry ?? "Unknown"] ?? 0) + 1;
    return acc;
  }, {})).sort((a, b) => b[1] - a[1]);
  const chip = "inline-flex items-center gap-1.5 rounded-full border border-[#2b3646] bg-[#1c2533] px-3 py-1.5 text-[12.5px] text-[#9ca3af]";
  return (
    <div className="flex flex-wrap gap-2">
      {e.config.pathways.filter((p) => p.enabled !== false).map((p, i) => (
        <span key={p.id} className={chip}>
          <span className="h-2 w-2 rounded-full" style={{ background: pathwayColor(p.id, i) }} />{p.label}
          <b className="font-mono font-medium text-[#f9fafb]">{short.filter((c) => memberPathways(c).some((m) => m.id === p.id)).length}</b>
        </span>
      ))}
      <span className={chip}>Multi-pathway <b className="font-mono font-medium text-[#f9fafb]">{short.filter((c) => memberPathways(c).length > 1).length}</b></span>
      {industries[0] && (
        <span className={chip}>Most common industry <b className="font-medium text-[#f9fafb]">{industries[0][0]}</b>
          <span className="font-mono">{industries[0][1]}/{short.length}</span></span>
      )}
    </div>
  );
}

// V · Q · G · M bars; 50 (the universe median) is marked
export function ProfileBars({ e, c, mini }: { e: Editing; c: CompanyResult; mini?: boolean }) {
  return (
    <div className={`grid ${mini ? "gap-1" : "gap-2"}`}>
      {factorScores(e.run, c).map(({ name, score }) => (
        <div key={name} title={`${name}: ${score === null ? "no data" : `${score}th percentile`}`}
          className={`grid items-center gap-2 text-[#9ca3af] ${mini ? "grid-cols-[12px_1fr_22px] text-[10.5px]" : "grid-cols-[80px_1fr_30px] text-xs"}`}>
          <span>{mini ? name[0] : name}</span>
          <i className={`relative overflow-hidden rounded-[3px] bg-white/[0.06] ${mini ? "h-[5px]" : "h-2"}`}>
            <b className="absolute inset-y-0 left-0 rounded-[3px] bg-gradient-to-r from-[#256abf] to-[#3987e5]" style={{ width: `${score === null ? 0 : Math.max(score, 3)}%` }} />
            <em className="absolute inset-y-0 left-1/2 w-px bg-white/35" />
          </i>
          <span className="text-right font-mono">{score ?? "–"}</span>
        </div>
      ))}
    </div>
  );
}

export function CompanyCards({ e, rows }: { e: Editing; rows: CompanyResult[] }) {
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(250px,1fr))] gap-3 p-3.5">
      {rows.map((c) => (
        <button key={c.ticker} type="button" onClick={() => e.onSelect?.(c.ticker)}
          className={`rounded-xl bg-[#212c3d] px-3 py-3 text-left transition-transform hover:-translate-y-0.5 ${c.shortlisted ? "" : "opacity-60"}`}>
          <div className="flex items-center gap-2.5">
            <Avatar c={c} />
            <div className="min-w-0 flex-1">
              <span className="font-mono text-[13px] font-semibold text-[#f9fafb]">{c.ticker}</span> <FlagCount c={c} />
              <p className="truncate text-xs text-[#d1d5db]">{c.name}</p>
            </div>
            <span className="font-mono text-xs text-[#e5e7eb]">{formatMetric(c.metrics.market_cap_usd, "usd")}</span>
          </div>
          <p className="mt-1.5 text-[11px] text-[#6b7280]">{c.industry}</p>
          <div className="mt-1.5"><PathwayBadges c={c} e={e} /></div>
          <div className="my-2.5 grid grid-cols-3 gap-1.5 text-[10.5px] text-[#9ca3af]">
            {([["EV/EBITDA", "ev_ebitda", "x"], ["FCF yld", "fcf_yield", "pct"], ["ROIC", "roic", "pct"]] as const).map(([l, k, u]) => (
              <div key={k}>{l}<b className="block font-mono text-[13px] font-medium text-[#f9fafb]">{formatMetric(c.metrics[k], u)}</b></div>
            ))}
          </div>
          <ProfileBars e={e} c={c} mini />
        </button>
      ))}
    </div>
  );
}
