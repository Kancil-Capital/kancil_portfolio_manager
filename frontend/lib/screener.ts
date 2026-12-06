import type {
  CompanyResult,
  FilterResult,
  ScreenerRun,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { ApiError } from "@/lib/apiError";

// ── Colours (from the design prototype) ────────────────────────────────────────

const BUILT_IN_PATHWAYS: Record<string, string> = {
  quality: "#a78bfa", value: "#34d399", growth: "#60a5fa", turnaround: "#fbbf24",
};
const CUSTOM_PATHWAYS = ["#f472b6", "#22d3ee", "#a3e635", "#fb923c"];

export function pathwayColor(id: string, index = 0): string {
  return BUILT_IN_PATHWAYS[id] ?? CUSTOM_PATHWAYS[index % CUSTOM_PATHWAYS.length];
}

// A stable colour per industry for the ticker avatars
const AVATARS = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9"];
export function industryColor(industry: string | null): string {
  let h = 0;
  for (const ch of industry ?? "") h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return AVATARS[h % AVATARS.length];
}

// ── Numbers ────────────────────────────────────────────────────────────────────

// Same rules as the backend's engine.format_value, so the page and the reasons agree
const USD_SIZES: [number, string][] = [[1e12, "tn"], [1e9, "bn"], [1e6, "m"]];
export function formatMetric(value: number | null | undefined, unit: string): string {
  if (value === null || value === undefined) return "n/a";
  switch (unit) {
    case "usd": {
      const size = USD_SIZES.find(([s]) => Math.abs(value) >= s);
      return size
        ? `$${(value / size[0]).toFixed(1)}${size[1]}`
        : `$${Math.round(value).toLocaleString("en-US")}`;
    }
    case "pct":
      return `${(value * 100).toFixed(1)}%`;
    case "pp":
      return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(1)}pp`;
    case "x":
      return `${value.toFixed(1)}x`;
    case "num":
      return value.toFixed(2);
    case "years":
      return `${value.toFixed(1)} yrs`;
    case "flag":
      return value >= 1 ? "yes" : "no";
    default:
      return String(value);
  }
}

export function regionLabel(region: string): string {
  return region === "gb" ? "UK" : region.toUpperCase();
}

// ── Steps ──────────────────────────────────────────────────────────────────────

export const STEPS = [
  { key: "investability", n: 1, label: "Market investability", color: "#3987e5",
    question: "Can the fund realistically hold it?",
    description: "Basic hygiene: can the fund actually buy and sell it? These gates rarely change between cycles." },
  { key: "history", n: 2, label: "Historical eligibility", color: "#199e70",
    question: "Is there enough history to analyse it?",
    description: "Is there enough reliable history to judge the business? Short histories are flagged, not punished." },
  { key: "pathways", n: 3, label: "Factor pathways", color: "#9085e9",
    question: "Which investment philosophy are we pursuing?",
    description: "Pick the philosophies to pursue. A company makes the shortlist if it fits any one of them." },
  { key: "shortlist", n: 4, label: "Research shortlist", color: "#c98500",
    question: "Which companies are worth researching, and why?",
    description: "Companies worth researching, with the reasons they qualified. Not buy or sell recommendations." },
] as const;

export type StepKey = (typeof STEPS)[number]["key"];

export function isStep(key: string): key is StepKey {
  return STEPS.some((s) => s.key === key);
}

// ── Results ────────────────────────────────────────────────────────────────────

export const memberPathways = (c: CompanyResult) => c.pathways.filter((p) => p.status === "member");

// Flags that count: both stages, and the pathways the company qualifies through
export function flagsOf(c: CompanyResult): FilterResult[] {
  return [...c.stage1, ...c.stage2, ...memberPathways(c).flatMap((p) => p.results)]
    .filter((r) => r.effect === "flag");
}

// Where a company leaves the screen: stage 1, 2, 3 (no pathway), or 0 if shortlisted
export function stageOut(c: CompanyResult): 0 | 1 | 2 | 3 {
  if (c.stage1_status === "excluded") return 1;
  if (c.stage2_status === "excluded") return 2;
  return c.shortlisted ? 0 : 3;
}

export function stepCounts(run: ScreenerRun): Record<StepKey, { count: number; detail: string }> {
  const all = run.companies;
  const investable = all.filter((c) => stageOut(c) !== 1);
  const eligible = all.filter((c) => c.eligible);
  const shortlist = all.filter((c) => c.shortlisted);
  const flagged = eligible.filter((c) => c.stage2.some((r) => r.effect === "flag")).length;
  return {
    investability: { count: investable.length, detail: `−${all.length - investable.length} excluded` },
    history: { count: eligible.length,
      detail: `−${investable.length - eligible.length} excluded · ${flagged} flagged` },
    pathways: { count: shortlist.length, detail: `${eligible.length - shortlist.length} match no pathway` },
    shortlist: { count: shortlist.length,
      detail: `${shortlist.filter((c) => flagsOf(c).length > 0).length} with flags` },
  };
}

// What to tell the analyst when the backend rejects their edit: its own words
// for a 422 (e.g. "duplicate ids: market_cap"), otherwise a plain failure
export function runErrorMessage(e: unknown): string {
  if (e instanceof ApiError && e.status === 422) {
    try {
      const detail = JSON.parse(e.body).detail;
      const msg = typeof detail === "string" ? detail : detail?.[0]?.msg;
      if (msg) return String(msg).replace(/^Value error, /, "");
    } catch {
      // not JSON: fall through
    }
  }
  return "Couldn't run the screen. Try again, or reset to the defaults.";
}

// ── Stage pages ────────────────────────────────────────────────────────────────

export interface Counts { pass: number; fail: number; unknown: number }

// Every filter is evaluated on every company, so these don't depend on filter order
export function countFilter(run: ScreenerRun, filterId: string): Counts {
  const counts = { pass: 0, fail: 0, unknown: 0 };
  for (const c of run.companies) {
    const r = [...c.stage1, ...c.stage2, ...c.pathways.flatMap((p) => p.results)]
      .find((x) => x.filter_id === filterId);
    if (!r) continue;
    if (r.outcome === "FAIL") counts.fail += 1;
    else if (r.outcome === "UNKNOWN") counts.unknown += 1;
    else counts.pass += 1;
  }
  return counts;
}

export function reasons(results: FilterResult[], effect: FilterResult["effect"]): string {
  return results.filter((r) => r.effect === effect).map((r) => r.reason).join("; ");
}

// Stage 1 sees the whole universe; stage 2 sees what stage 1 kept
export function stageLists(run: ScreenerRun, stage: 1 | 2) {
  const of = (c: CompanyResult) => (stage === 1 ? c.stage1 : c.stage2);
  const input = run.companies.filter((c) => stage === 1 || stageOut(c) !== 1);
  const kept = input.filter((c) => stageOut(c) !== stage);
  return {
    input, kept,
    removed: input.filter((c) => stageOut(c) === stage),
    flagged: kept.filter((c) => of(c).some((r) => r.effect === "flag")),
    resultsOf: of,
  };
}

// ── Pathways page ──────────────────────────────────────────────────────────────

// Shortlisted through this pathway (eligible and a member)
export const pathwayMembers = (run: ScreenerRun, id: string) =>
  run.companies.filter((c) => c.shortlisted && c.pathways.some((p) => p.id === id && p.status === "member"));

const blocking = (r: FilterResult) => r.mode === "hard" && r.enabled !== false && r.effect === "exclude";

// Eligible companies in no pathway, with the active pathway they come closest to:
// the one with the fewest blocking hard conditions
export function nearMisses(run: ScreenerRun) {
  return run.companies
    .filter((c) => c.eligible && !c.shortlisted)
    .flatMap((c) => {
      const candidates = c.pathways
        .filter((p) => p.status !== "off" && p.results.some((r) => r.mode === "hard" && r.enabled !== false))
        .map((p) => ({ pathway: p, blocks: p.results.filter(blocking) }))
        .sort((a, b) => a.blocks.length - b.blocks.length);
      const best = candidates[0];
      return best ? [{ company: c, pathway: best.pathway, reasons: best.blocks.map((r) => r.reason).join("; ") }] : [];
    })
    .sort((a, b) => a.reasons.split("; ").length - b.reasons.split("; ").length);
}

// ── Shortlist table ────────────────────────────────────────────────────────────

// The backend's own verdict on a metric for the table's pass / fail tint: the
// condition on it in a pathway the company qualifies through, else in any active
// pathway. Thresholds per region and per pathway are already applied there.
export function cellResult(c: CompanyResult, metric: string) {
  const active = [...memberPathways(c), ...c.pathways.filter((p) => p.status === "not_member")];
  for (const p of active) {
    const r = p.results.find((x) => x.metric === metric && x.enabled !== false && x.mode !== "desc"
      && (x.outcome === "PASS" || x.outcome === "FAIL"));
    if (r) return { pass: r.outcome === "PASS", pathway: p.label, reason: r.reason };
  }
  return null;
}

export type SortKey = "ticker" | "pathways" | "flags" | string; // or a metric key

// Missing values sort last whichever way the column is sorted
export function sortCompanies(list: CompanyResult[], key: SortKey, dir: 1 | -1): CompanyResult[] {
  const value = (c: CompanyResult): number | string | null =>
    key === "ticker" ? c.ticker
      : key === "pathways" ? memberPathways(c).length * 10 - flagsOf(c).length * 0.1
        : key === "flags" ? flagsOf(c).length
          : (c.metrics[key] ?? null);
  return [...list].sort((a, b) => {
    const x = value(a);
    const y = value(b);
    if (x === null) return y === null ? 0 : 1;
    if (y === null) return -1;
    return (x > y ? 1 : x < y ? -1 : 0) * dir;
  });
}

export function toCsv(list: CompanyResult[], metrics: string[]): string {
  const cell = (v: unknown) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const rows = list.map((c) => [c.ticker, c.name, c.industry ?? "", regionLabel(c.region),
    ...metrics.map((m) => c.metrics[m] ?? ""), memberPathways(c).map((p) => p.label).join("; "),
    flagsOf(c).length]);
  return [["ticker", "name", "industry", "region", ...metrics, "pathways", "flags"], ...rows]
    .map((r) => r.map(cell).join(",")).join("\n");
}
