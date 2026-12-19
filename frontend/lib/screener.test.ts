import { describe, expect, test } from "bun:test";
import type {
  CompanyResult,
  FilterResult,
  ScreenerRun,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { ApiError } from "@/lib/apiError";
import {
  cellResult,
  countFilter,
  factorScores,
  flowColumns,
  formatCondition,
  flagsOf,
  formatMetric,
  industryColor,
  isStep,
  nearMisses,
  pathwayMembers,
  pathwayVerdict,
  percentile,
  sortCompanies,
  pathwayColor,
  reasons,
  regionLabel,
  researchAccess,
  runErrorMessage,
  stageLists,
  stageOut,
  stepCounts,
  toCsv,
} from "./screener";

export const result = (effect: FilterResult["effect"], over: Partial<FilterResult> = {}): FilterResult => ({
  filter_id: "x", metric: "m", label: "M", value: 1, op: ">=", threshold: 1, mode: "soft",
  outcome: effect === "none" ? "PASS" : "FAIL", effect, reason: "", enabled: true, ...over,
});

export function company(ticker: string, over: Partial<CompanyResult> = {}): CompanyResult {
  return {
    ticker, name: ticker, exchange: "NYQ", region: "us", industry: "Oil & Gas E&P",
    metrics: { market_cap_usd: 1e9 }, stage1: [result("none")], stage2: [result("none")],
    stage1_status: "pass", stage2_status: "pass", eligible: true, shortlisted: true,
    pathways: [{ id: "value", label: "Value", status: "member", results: [result("none")] }],
    ...over,
  };
}

export const run = (companies: CompanyResult[]) => ({ companies }) as ScreenerRun;

const OUT1 = { stage1_status: "excluded", eligible: false, shortlisted: false } as const;

describe("formatMetric", () => {
  test("matches the backend's units", () => {
    expect(formatMetric(2.1e11, "usd")).toBe("$210.0bn");
    expect(formatMetric(950, "usd")).toBe("$950");
    expect(formatMetric(0.162, "pct")).toBe("16.2%");
    expect(formatMetric(-0.02, "pp")).toBe("-2.0pp");
    expect(formatMetric(4.26, "x")).toBe("4.3x");
    expect(formatMetric(0.851, "num")).toBe("0.85");
    expect(formatMetric(0, "flag")).toBe("no");
  });

  test("missing values say n/a, never zero", () => {
    expect(formatMetric(null, "pct")).toBe("n/a");
  });
});

test("colours: built-in pathways fixed, custom ones cycle, industries stable", () => {
  expect(pathwayColor("value")).toBe("#34d399");
  expect(pathwayColor("custom-1", 0)).not.toBe(pathwayColor("custom-2", 1));
  expect(industryColor("Oil & Gas E&P")).toBe(industryColor("Oil & Gas E&P"));
});

test("regionLabel and isStep", () => {
  expect(regionLabel("gb")).toBe("UK");
  expect(isStep("pathways")).toBe(true);
  expect(isStep("nope")).toBe(false);
});

test("stageOut names where a company leaves the screen", () => {
  expect(stageOut(company("A"))).toBe(0);
  expect(stageOut(company("B", OUT1))).toBe(1);
  expect(stageOut(company("C", { stage2_status: "excluded", eligible: false, shortlisted: false }))).toBe(2);
  expect(stageOut(company("D", { shortlisted: false }))).toBe(3);
});

test("flags count only stages and the pathways a company qualifies through", () => {
  const c = company("A", {
    stage2: [result("flag")],
    pathways: [
      { id: "value", label: "Value", status: "member", results: [result("flag")] },
      { id: "growth", label: "Growth", status: "not_member", results: [result("flag")] },
    ],
  });
  expect(flagsOf(c)).toHaveLength(2);
});

test("stepCounts follows the funnel", () => {
  const counts = stepCounts(run([
    company("A"),
    company("B", OUT1),
    company("C", { stage2: [result("flag")] }),
    company("D", { shortlisted: false, pathways: [] }),
  ]));
  expect(Object.values(counts).map((s) => [s.count, s.detail])).toEqual([
    [3, "−1 excluded"],
    [3, "−0 excluded · 1 flagged"],
    [2, "1 match no pathway"],
    [2, "1 with flags"],
  ]);
});

test("runErrorMessage uses the backend's words for a rejected edit", () => {
  const pydantic = JSON.stringify({ detail: [{ msg: "Value error, duplicate ids: market_cap" }] });
  expect(runErrorMessage(new ApiError(422, pydantic))).toBe("duplicate ids: market_cap");
  expect(runErrorMessage(new ApiError(422, JSON.stringify({ detail: "Only cycle 2026-C1 can be screened" }))))
    .toBe("Only cycle 2026-C1 can be screened");
  expect(runErrorMessage(new ApiError(500, "boom"))).toMatch(/Couldn't run the screen/);
  expect(runErrorMessage(new Error("offline"))).toMatch(/Couldn't run the screen/);
});

describe("stage pages", () => {
  const failed = (id: string, effect: FilterResult["effect"], outcome: FilterResult["outcome"] = "FAIL") =>
    result(effect, { filter_id: id, outcome, reason: `${id} failed` });
  const companies = [
    company("A"),
    company("B", { ...OUT1, stage1: [failed("cap", "exclude")] }),
    company("C", { stage2: [failed("years", "flag"), failed("reports", "flag", "UNKNOWN")] }),
  ];

  test("countFilter counts one filter's outcomes across every company", () => {
    expect(countFilter(run(companies), "cap")).toEqual({ pass: 0, fail: 1, unknown: 0 });
    expect(countFilter(run(companies), "reports")).toEqual({ pass: 0, fail: 0, unknown: 1 });
    expect(countFilter(run(companies), "x")).toEqual({ pass: 3, fail: 0, unknown: 0 });
  });

  test("stage 1 sees everyone; stage 2 only what stage 1 kept", () => {
    const one = stageLists(run(companies), 1);
    expect([one.input.length, one.removed.map((c) => c.ticker), one.kept.length]).toEqual([3, ["B"], 2]);
    const two = stageLists(run(companies), 2);
    expect([two.input.length, two.flagged.map((c) => c.ticker)]).toEqual([2, ["C"]]);
  });

  test("reasons joins the results with one effect", () => {
    expect(reasons(companies[2].stage2, "flag")).toBe("years failed; reports failed");
  });
});

describe("pathways page", () => {
  const hard = (id: string, effect: FilterResult["effect"]) =>
    result(effect, { filter_id: id, mode: "hard", reason: `${id} failed` });
  const pathway = (id: string, status: "member" | "not_member" | "off", results: FilterResult[]) =>
    ({ id, label: id, status, results });
  const miss = company("MISS", { shortlisted: false, pathways: [
    pathway("quality", "not_member", [hard("roic", "exclude"), hard("roe", "exclude")]),
    pathway("value", "not_member", [hard("fcf", "exclude"), hard("ev", "none")]),
    pathway("growth", "off", []),
  ] });

  test("pathwayMembers counts shortlisted members only", () => {
    const out = company("OUT", { ...OUT1, pathways: [pathway("value", "member", [])] });
    expect(pathwayMembers(run([company("A"), out]), "value").map((c) => c.ticker)).toEqual(["A"]);
  });

  test("nearMisses names the closest active pathway and what blocks it", () => {
    expect(nearMisses(run([company("A"), miss])).map((m) => [m.company.ticker, m.pathway.id, m.reasons]))
      .toEqual([["MISS", "value", "fcf failed"]]);
  });
});

describe("shortlist table", () => {
  test("cellResult takes the backend's verdict, preferring a pathway the company is in", () => {
    const r = (outcome: FilterResult["outcome"], over: Partial<FilterResult> = {}) =>
      result(outcome === "PASS" ? "none" : "flag", { metric: "interest_cover", outcome, reason: outcome, ...over });
    const c = company("A", { pathways: [
      { id: "quality", label: "Quality", status: "not_member", results: [r("FAIL")] },
      { id: "value", label: "Value", status: "member", results: [r("PASS")] },
      { id: "off", label: "Off", status: "off", results: [r("FAIL", { metric: "roic" })] },
    ] });
    expect(cellResult(c, "interest_cover")).toEqual({ pass: true, pathway: "Value", reason: "PASS" });
    expect(cellResult(c, "roic")).toBeNull(); // only in a pathway that is off
    const desc = company("B", { pathways: [{ id: "value", label: "Value", status: "member",
      results: [r("PASS", { metric: "pb", mode: "desc" })] }] });
    expect(cellResult(desc, "pb")).toBeNull();
  });

  test("sortCompanies puts missing values last both ways", () => {
    const list = [company("A", { metrics: { roic: 0.1 } }), company("B", { metrics: {} }),
      company("C", { metrics: { roic: 0.3 } })];
    expect(sortCompanies(list, "roic", -1).map((c) => c.ticker)).toEqual(["C", "A", "B"]);
    expect(sortCompanies(list, "roic", 1).map((c) => c.ticker)).toEqual(["A", "C", "B"]);
    expect(sortCompanies(list, "ticker", 1).map((c) => c.ticker)).toEqual(["A", "B", "C"]);
  });

  test("toCsv quotes commas and lists pathways", () => {
    const csv = toCsv([company("A", { name: "Acme, Inc.", metrics: { roic: 0.2 } })], ["roic"]);
    expect(csv.split("\n")).toEqual([
      "ticker,name,industry,region,roic,pathways,flags",
      'A,"Acme, Inc.",Oil & Gas E&P,US,0.2,Value,0',
    ]);
  });
});

describe("factor profile", () => {
  const universe = run([
    company("A", { metrics: { roic: 0.1, ev_ebitda: 4 } }),
    company("B", { metrics: { roic: 0.2, ev_ebitda: 8 } }),
    company("C", { metrics: { roic: 0.3, ev_ebitda: -2 } }),
  ]);

  test("percentile ranks within the universe, lower-is-better flips", () => {
    expect(percentile(universe, universe.companies[2], "roic", true)).toBe(100);
    expect(percentile(universe, universe.companies[0], "ev_ebitda", false)).toBe(100);
    expect(percentile(universe, universe.companies[2], "ev_ebitda", false)).toBeNull(); // negative EBITDA
  });

  test("factorScores averages a factor's metrics and says null without data", () => {
    const scores = factorScores(universe, universe.companies[1]);
    expect(scores.find((f) => f.name === "Quality")?.score).toBe(50);
    expect(scores.find((f) => f.name === "Momentum")?.score).toBeNull();
  });
});

test("flowColumns follows the funnel and splits the shortlist by pathway", () => {
  const two = { id: "growth", label: "Growth", status: "member" as const, results: [] };
  const cols = flowColumns(run([
    company("A"), company("B"), company("C", { pathways: [...company("C").pathways, two] }),
    company("D", OUT1),
  ]), (id) => [id, "#fff"]);
  expect(cols.map((col) => col.map((n) => `${n.id}:${n.n}`))).toEqual([
    ["u:4"], ["s1:3", "x1:1"], ["s2:3"], ["sh:3"], ["p_value:2", "multi:1"],
  ]);
});

test("drawer wording: pathway verdicts and conditions", () => {
  expect(pathwayVerdict(company("A"), "member")).toBe("qualifies");
  expect(pathwayVerdict(company("B", OUT1), "member")).toBe("would qualify, but not eligible");
  expect(pathwayVerdict(company("A"), "off")).toBe("pathway off");
  expect(formatCondition(result("none", { op: "<=", threshold: 1 }), "x")).toBe("≤ 1.0x");
  expect(formatCondition(result("none", { threshold: [0, 5] }), "x")).toBe("0.0x–5.0x");
  expect(formatCondition(result("none", { threshold: null }), "x")).toBe("");
});

test("researchAccess: tracked opens, members can track, viewers are told why not", () => {
  expect(researchAccess("XOM", ["XOM"], false)).toMatchObject({ open: true, label: "Open in Research" });
  expect(researchAccess("CVX", ["XOM"], true)).toMatchObject({ open: true, label: "Track and open in Research" });
  const viewer = researchAccess("CVX", ["XOM"], false);
  expect(viewer.open).toBe(false);
  expect(viewer.note).toMatch(/can't add tickers/);
});
