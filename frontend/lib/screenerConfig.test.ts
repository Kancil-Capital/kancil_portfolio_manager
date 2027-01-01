import { describe, expect, test } from "bun:test";
import type {
  MetricDefinition,
  ScreenerConfigInput,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import {
  addFilter, addPathway, findFilter, modePatch, removeFilter, removePathway, resetFilter,
  toYaml, updateFilter, updatePathway,
} from "./screenerConfig";

const CONFIG: ScreenerConfigInput = {
  cycle: "2026-C1",
  theme: { name: "Energy", sectors: ["Energy"] },
  universe: { regions: ["us", "gb"], exchanges: ["LSE", "NYQ"] },
  eligibility: [{ id: "market_cap", stage: 1, metric: "market_cap_usd", op: ">=", threshold: 1e9,
    mode: "hard", missing: "exclude", enabled: true, rationale: "Big enough to hold." }],
  pathways: [{ id: "value", label: "Value opportunities", thesis: "Too pessimistic.", conditions: [
    { id: "pb", metric: "pb", op: ">=", threshold: null, mode: "desc", missing: "ignore" },
  ] }],
};
const ROE = { key: "roe", default_op: ">=", default_threshold: 0.12 } as MetricDefinition;

test("findFilter and updateFilter address stage filters and pathway conditions", () => {
  expect(findFilter(CONFIG, "market_cap")?.threshold).toBe(1e9);
  const edited = updateFilter(CONFIG, "value.pb", { enabled: false });
  expect(findFilter(edited, "value.pb")?.enabled).toBe(false);
  expect(findFilter(CONFIG, "value.pb")?.enabled).toBeUndefined(); // original untouched
});

test("removeFilter and resetFilter", () => {
  expect(findFilter(removeFilter(CONFIG, "market_cap"), "market_cap")).toBeUndefined();
  const edited = updateFilter(CONFIG, "market_cap", { threshold: 5e9 });
  expect(findFilter(resetFilter(edited, CONFIG, "market_cap"), "market_cap")?.threshold).toBe(1e9);
});

describe("modePatch", () => {
  const f = { id: "roe", metric: "roe", op: ">=" as const, threshold: 0.15 };
  test("sets the missing-data rule with the mode", () => {
    expect(modePatch(f, "hard", ROE, 3).missing).toBe("exclude");
    expect(modePatch(f, "hard", ROE, 2).missing).toBe("flag"); // short history is flagged
    expect(modePatch(f, "soft", ROE, 1).missing).toBe("flag");
    expect(modePatch(f, "desc", ROE, 3).missing).toBe("ignore");
  });
  test("a descriptive filter that starts acting gets the metric's default threshold", () => {
    expect(modePatch({ ...f, threshold: null }, "soft", ROE, 3)).toMatchObject({ threshold: 0.12, op: ">=" });
    expect(modePatch(f, "soft", ROE, 3).threshold).toBe(0.15);
  });
});

test("addFilter uses the metric's defaults and a unique id", () => {
  const once = addFilter(CONFIG, { pathway: "value" }, ROE);
  const twice = addFilter(once, { pathway: "value" }, ROE);
  expect(twice.pathways[0].conditions.map((c) => c.id)).toEqual(["pb", "roe", "roe_2"]);
  const stage2 = addFilter(CONFIG, { stage: 2 }, ROE).eligibility[1];
  expect(stage2).toMatchObject({ stage: 2, mode: "soft", missing: "flag", threshold: 0.12 });
});

test("pathways can be added, edited and removed", () => {
  const added = addPathway(CONFIG, "Dividend payers!", "Cash today.");
  expect(added.pathways[1]).toMatchObject({ id: "dividend_payers", conditions: [] });
  expect(updatePathway(added, "dividend_payers", { enabled: false }).pathways[1].enabled).toBe(false);
  expect(removePathway(added, "value").pathways.map((p) => p.id)).toEqual(["dividend_payers"]);
});

test("new ids never clash across stage filters and pathways", () => {
  expect(addPathway(CONFIG, "Market cap", "").pathways[1].id).toBe("market_cap_2");
  expect(addPathway(CONFIG, "Value", "").pathways[1].id).toBe("value_2");
  const pathwayNamedRoe = addPathway(CONFIG, "ROE", "");
  expect(addFilter(pathwayNamedRoe, { stage: 2 }, ROE).eligibility[1].id).toBe("roe_2");
});

test("toYaml writes the screen in screener_config.yaml's shape", () => {
  const yaml = toYaml(CONFIG);
  expect(yaml).toContain("cycle: 2026-C1");
  expect(yaml).toContain('  - id: market_cap\n    stage: 1\n    metric: market_cap_usd\n    op: ">="\n    threshold: 1000000000');
  expect(yaml).toContain('    rationale: "Big enough to hold."');
  expect(yaml).toContain('      - id: pb\n        metric: pb\n        op: ">="\n        mode: desc'); // no threshold line
  expect(yaml).toContain('    thesis: "Too pessimistic."');
});
