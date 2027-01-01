import { describe, expect, test } from "bun:test";
import {
  formatUtcDateTime,
  formatUtcDay,
  isStale,
  isThinGap,
  nameWords,
  readSearchState,
  searchHref,
  suggestTicker,
  tickerToOpen,
} from "./searchState";

const TICKERS = [
  { ticker: "NVDA", name: "NVIDIA Corporation", status: "tracking" },
  { ticker: "AAPL", name: "Apple Inc.", status: "held" },
  { ticker: "ASML", name: "ASML Holding N.V.", status: "tracking" },
  { ticker: "MU", name: "Micron Technology, Inc.", status: "new" },
  { ticker: "GM", name: "General Motors Company", status: "tracking" },
  { ticker: "GE", name: "General Electric Company", status: "tracking" },
  { ticker: "AI", name: "C3.ai, Inc.", status: "tracking" },      // a ticker that's a word
  { ticker: "AMD", name: "Advanced Micro Devices, Inc.", status: "untracked" },
];

describe("tickerToOpen", () => {
  test.each([
    ["NVDA", "NVDA"],
    ["  NVDA ", "NVDA"],
    ["MU", "MU"],              // a 2-letter ticker still matches exactly
    ["AI", "AI"],              // in capitals it's the ticker
    ["$aapl", "AAPL"],         // "$" says ticker, in any case
    ["$NVDA", "NVDA"],
    [" $ asml", "ASML"],
  ])("%p opens %p", (q, ticker) => {
    expect(tickerToOpen(q, TICKERS)).toBe(ticker);
  });

  test.each([
    "nvda",                    // lower case is a topic search (with a link)
    "Nvda",
    "ai",                      // the CTO's example: AI news, not C3.ai's page
    "NVIDIA",                  // a company name, even in capitals, isn't a ticker
    "Apple",
    "AMD",                     // untracked
    "$AMD",
    "$",
    "TSLA",                    // not tracked at all
    "Technology",
    "",
    "   ",
  ])("%p searches stored news", (q) => {
    expect(tickerToOpen(q, TICKERS)).toBeNull();
  });

  test("with no tickers loaded, everything searches", () => {
    expect(tickerToOpen("NVDA", [])).toBeNull();
  });
});

describe("suggestTicker", () => {
  test.each([
    ["nvda", "NVDA"],
    ["ai", "AI"],
    ["  $aapl ", "AAPL"],
    ["NVIDIA", "NVDA"],
    ["nvidia corp", "NVDA"],
    ["Apple", "AAPL"],
    ["apple inc.", "AAPL"],
    ["ASML Holding", "ASML"],
    ["Micron", "MU"],
    ["micron technology", "MU"],
    ["General Motors", "GM"],
  ])("%p suggests %p", (q, ticker) => {
    expect(suggestTicker(q, TICKERS)).toBe(ticker);
  });

  test.each([
    "Technology",          // a sector: the backend's sector view
    "tech",                // not the start of "Micron Technology"
    "export controls",
    '"AI chips" -nvidia',  // a theme mentioning a company is still a theme
    "General",             // two companies start with it: ambiguous
    "AMD",                 // untracked
    "Advanced Micro",      // untracked, by name
    "Mi",                  // under 3 letters, and not a ticker
    "",
    "   ",
  ])("%p suggests nothing", (q) => {
    expect(suggestTicker(q, TICKERS)).toBeNull();
  });
});

describe("nameWords", () => {
  test("drops punctuation and trailing company suffixes", () => {
    expect(nameWords("ASML Holding N.V.")).toEqual(["asml"]);
    expect(nameWords("Micron Technology, Inc.")).toEqual(["micron", "technology"]);
    expect(nameWords("Johnson & Johnson")).toEqual(["johnson", "&", "johnson"]);
  });

  test("never strips a name down to nothing", () => {
    expect(nameWords("Group")).toEqual(["group"]);
  });
});

describe("Sentiment Portal URL state", () => {
  const params = (s: string) => new URLSearchParams(s);

  test("round-trips through the URL", () => {
    for (const mode of ["auto", "theme"] as const) {
      const state = { q: '"AI chips" -nvidia', days: 90 as const, conf: 0.5, mode };
      const href = searchHref(state);
      expect(href.startsWith("/sentiment-portal?")).toBe(true);
      expect(readSearchState(params(href.split("?")[1]))).toEqual(state);
    }
  });

  test("auto mode, the default, stays out of the URL", () => {
    expect(searchHref({ q: "tariff", days: 30, conf: 0.25, mode: "auto" })).not.toContain("mode");
    expect(searchHref({ q: "Technology", days: 30, conf: 0.25, mode: "theme" })).toContain("mode=theme");
  });

  test("missing or invalid values fall back to the defaults", () => {
    expect(readSearchState(params(""))).toEqual({ q: "", days: 30, conf: 0.25, mode: "auto" });
    expect(readSearchState(params("q=%20tariff%20&days=14&conf=0.3&mode=sector"))).toEqual({
      q: "tariff", days: 30, conf: 0.25, mode: "auto",
    });
    expect(readSearchState(params("q=x&days=abc&conf=")).days).toBe(30);
  });

  test("q is capped at the backend's 100 characters", () => {
    expect(readSearchState(params(`q=${"a".repeat(150)}`)).q).toHaveLength(100);
  });
});

describe("display helpers", () => {
  test("dates are shown in UTC, whatever the browser's timezone", () => {
    expect(formatUtcDay("2026-11-24")).toBe("Nov 24");
    expect(formatUtcDateTime("2026-11-29T23:53:04.429809Z")).toBe("29 Nov 2026, 23:53 UTC");
  });

  test("data is stale after 26 hours, or when nothing was ever scraped", () => {
    const now = Date.parse("2026-12-03T12:00:00Z");
    expect(isStale("2026-12-02T11:00:00Z", now)).toBe(false); // 25h
    expect(isStale("2026-12-02T09:00:00Z", now)).toBe(true);  // 27h
    expect(isStale(null, now)).toBe(true);
  });

  test("a gap is thin when either side has under 3 articles", () => {
    expect(isThinGap(3, 3)).toBe(false);
    expect(isThinGap(2, 50)).toBe(true);
    expect(isThinGap(50, 2)).toBe(true);
  });
});
