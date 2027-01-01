import type {
  EligibilityFilter,
  Filter,
  MetricDefinition,
  ScreenerConfigInput as Config,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

// Pure edits on a config: each returns a new config, so React state stays immutable.
// Filter ids match FilterResult.filter_id: "market_cap" or "quality.roic".

export type Target = { stage: 1 | 2 } | { pathway: string };
type Mode = NonNullable<Filter["mode"]>;

export function findFilter(config: Config, id: string): Filter | undefined {
  const [pathway, cond] = id.includes(".") ? id.split(".") : [null, id];
  if (!pathway) return config.eligibility.find((f) => f.id === cond);
  return config.pathways.find((p) => p.id === pathway)?.conditions.find((c) => c.id === cond);
}

function mapFilters(config: Config, id: string, fn: (f: Filter) => Filter | null): Config {
  const [pathway, cond] = id.includes(".") ? id.split(".") : [null, id];
  const apply = <T extends Filter>(list: T[]) =>
    list.flatMap((f) => (f.id === cond ? [fn(f) as T | null].filter((x): x is T => x !== null) : [f]));
  return pathway
    ? { ...config, pathways: config.pathways.map((p) => (p.id === pathway ? { ...p, conditions: apply(p.conditions) } : p)) }
    : { ...config, eligibility: apply(config.eligibility) };
}

export const updateFilter = (config: Config, id: string, patch: Partial<Filter>) =>
  mapFilters(config, id, (f) => ({ ...f, ...patch }));

export const removeFilter = (config: Config, id: string) => mapFilters(config, id, () => null);

export function resetFilter(config: Config, defaults: Config, id: string): Config {
  const original = findFilter(defaults, id);
  return original ? mapFilters(config, id, () => original) : config;
}

// Switching mode also sets what missing data does, as the prototype does: hard gates
// exclude unknowns (except history, where short records are flagged), soft ones flag,
// descriptive ones ignore. A threshold appears when a descriptive filter starts acting.
export function modePatch(f: Filter, mode: Mode, m: MetricDefinition, stage: 1 | 2 | 3): Partial<Filter> {
  const missing = mode === "desc" ? "ignore" : mode === "hard" && stage !== 2 ? "exclude" : "flag";
  const threshold = f.threshold ?? (mode === "desc" ? null : m.default_threshold);
  const op = f.threshold === null || f.threshold === undefined ? (m.default_op as Filter["op"]) : f.op;
  return { mode, missing, threshold, op };
}

function uniqueId(base: string, taken: string[]): string {
  let id = base;
  for (let i = 2; taken.includes(id); i++) id = `${base}_${i}`;
  return id;
}

export function addFilter(config: Config, target: Target, m: MetricDefinition): Config {
  const stage = "stage" in target ? target.stage : 3;
  const base: Filter = { id: m.key, metric: m.key, op: m.default_op as Filter["op"],
    threshold: m.default_threshold, enabled: true,
    mode: stage === 1 ? "hard" : "soft", missing: stage === 1 ? "exclude" : "flag" };
  if ("stage" in target) {
    const f: EligibilityFilter = { ...base, id: uniqueId(m.key, topLevelIds(config)), stage: target.stage };
    return { ...config, eligibility: [...config.eligibility, f] };
  }
  return { ...config, pathways: config.pathways.map((p) => p.id !== target.pathway ? p : {
    ...p, conditions: [...p.conditions, { ...base, id: uniqueId(m.key, p.conditions.map((c) => c.id)) }],
  }) };
}

// Stage filter ids and pathway ids share one namespace on the backend, which
// rejects a config where they clash (a pathway named "Market cap" = market_cap)
const topLevelIds = (config: Config) => [...config.eligibility, ...config.pathways].map((x) => x.id);

export function addPathway(config: Config, label: string, thesis: string): Config {
  const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "pathway";
  const id = uniqueId(slug, topLevelIds(config));
  return { ...config, pathways: [...config.pathways, { id, label, thesis, enabled: true, conditions: [] }] };
}

export const updatePathway = (config: Config, id: string, patch: Partial<Config["pathways"][number]>) =>
  ({ ...config, pathways: config.pathways.map((p) => (p.id === id ? { ...p, ...patch } : p)) });

export const removePathway = (config: Config, id: string) =>
  ({ ...config, pathways: config.pathways.filter((p) => p.id !== id) });

// ── View config: the current screen as screener_config.yaml ───────────────────

const q = (v: unknown) => JSON.stringify(v); // JSON strings and numbers are valid YAML

function yamlFilter(f: Filter & { stage?: number }, pad: string): string {
  const lines = [`- id: ${f.id}`, ...(f.stage ? [`  stage: ${f.stage}`] : []), `  metric: ${f.metric}`,
    `  op: ${q(f.op ?? ">=")}`, ...(f.threshold !== null && f.threshold !== undefined ? [`  threshold: ${q(f.threshold)}`] : []),
    ...(f.by_region && Object.keys(f.by_region).length ? [`  by_region: ${q(f.by_region)}`] : []),
    `  mode: ${f.mode ?? "soft"}`, `  missing: ${f.missing ?? "flag"}`, `  enabled: ${f.enabled ?? true}`,
    ...(f.rationale ? [`  rationale: ${q(f.rationale)}`] : []),
    ...(f.limitations ? [`  limitations: ${q(f.limitations)}`] : [])];
  return lines.map((l) => pad + l).join("\n");
}

export function toYaml(c: Config): string {
  return [
    `cycle: ${c.cycle}`,
    `theme:\n  name: ${q(c.theme.name)}\n  sectors: ${q(c.theme.sectors)}`,
    `universe:\n  regions: ${q(c.universe.regions)}\n  exchanges: ${q(c.universe.exchanges)}`,
    `eligibility:\n${c.eligibility.map((f) => yamlFilter(f, "  ")).join("\n")}`,
    `pathways:\n${c.pathways.map((p) => [`  - id: ${p.id}`, `    label: ${q(p.label)}`,
      `    enabled: ${p.enabled ?? true}`, `    thesis: ${q(p.thesis ?? "")}`, `    risk: ${q(p.risk ?? "")}`,
      `    conditions:${p.conditions.length ? "" : " []"}`, ...p.conditions.map((f) => yamlFilter(f, "      "))].join("\n")).join("\n")}`,
  ].join("\n\n") + "\n";
}
