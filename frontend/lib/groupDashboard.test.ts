import { describe, expect, test } from "bun:test";

import { ApiError } from "@/lib/apiError";
import {
  addErrorMessage,
  formatChange,
  kpis,
  newsFor,
  nextSort,
  undoErrorMessage,
  sortRows,
  upcomingEarnings,
} from "@/lib/groupDashboard";
import type {
  ArticleWithTickers,
  GroupDashboardTicker,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

const NOW = new Date("2026-11-29T12:00:00Z");

const row = (
  ticker: string,
  change: number | null,
  sentiment: number | null,
  daysToEarnings: number | null,
  addedAt = "2026-11-01T00:00:00Z",
): GroupDashboardTicker => ({
  ticker,
  name: ticker,
  added_by: "analyst@kancil.test",
  added_by_user_id: null,
  added_at: addedAt,
  sentiment_ready: true,
  snapshot: {
    price: 100,
    change_pct: change,
    sentiment_7d: sentiment,
    next_earnings: daysToEarnings === null ? null : "2026-12-05",
    days_to_earnings: daysToEarnings,
  },
});

const NVDA = row("NVDA", 0.0184, 0.41, 6, "2026-11-27T09:00:00Z");
const MSFT = row("MSFT", -0.0037, 0.22, 60);
const AMD = row("AMD", -0.0211, null, null);
const ASML = row("ASML", null, -0.09, 12, "2026-11-28T09:00:00Z");
const ROWS = [NVDA, MSFT, AMD, ASML];
const tickers = (rows: GroupDashboardTicker[]) => rows.map((r) => r.ticker);

describe("sorting", () => {
  test("no sort keeps the list order", () => {
    expect(tickers(sortRows(ROWS, null))).toEqual(["NVDA", "MSFT", "AMD", "ASML"]);
  });

  test("by 1D change, unknown values last either way", () => {
    expect(tickers(sortRows(ROWS, { key: "change", dir: "desc" }))).toEqual(["NVDA", "MSFT", "AMD", "ASML"]);
    expect(tickers(sortRows(ROWS, { key: "change", dir: "asc" }))).toEqual(["AMD", "MSFT", "NVDA", "ASML"]);
  });

  test("by sentiment", () => {
    expect(tickers(sortRows(ROWS, { key: "sentiment", dir: "desc" }))).toEqual(["NVDA", "MSFT", "ASML", "AMD"]);
  });

  test("doesn't mutate its input", () => {
    const input = [...ROWS];
    sortRows(input, { key: "change", dir: "asc" });
    expect(tickers(input)).toEqual(tickers(ROWS));
  });

  test("header clicks cycle desc → asc → off, and switch columns", () => {
    const desc = nextSort(null, "change");
    expect(desc).toEqual({ key: "change", dir: "desc" });
    const asc = nextSort(desc, "change");
    expect(asc).toEqual({ key: "change", dir: "asc" });
    expect(nextSort(asc, "change")).toBeNull();
    expect(nextSort(asc, "sentiment")).toEqual({ key: "sentiment", dir: "desc" });
  });
});

describe("kpis", () => {
  test("counts, average over scored rows only, earnings soon, added this week", () => {
    const k = kpis(ROWS, NOW);
    expect(k.tracked).toBe(4);
    expect(k.scored).toBe(3);
    expect(k.avgSentiment).toBeCloseTo((0.41 + 0.22 - 0.09) / 3, 10);
    expect(tickers(k.earningsSoon)).toEqual(["NVDA", "ASML"]);
    expect(k.addedThisWeek).toBe(2);
  });

  test("an empty list", () => {
    expect(kpis([], NOW)).toEqual({ tracked: 0, avgSentiment: null, scored: 0, earningsSoon: [], addedThisWeek: 0 });
  });

  test("upcomingEarnings sorts soonest first within the window", () => {
    expect(tickers(upcomingEarnings(ROWS, 60))).toEqual(["NVDA", "ASML", "MSFT"]);
    expect(tickers(upcomingEarnings(ROWS, 5))).toEqual([]);
  });
});

describe("newsFor", () => {
  const article = (id: string, tagged: string[]): ArticleWithTickers => ({
    id, title: id, url: "https://x.test", source: "FT", timestamp: "2026-11-29T00:00:00Z",
    sentiment: 0, confidence: 1, tickers: tagged,
  });
  const news = [article("a", ["NVDA"]), article("b", ["ASML", "NVDA"]), article("c", ["ASML"])];

  test("all articles, or only those tagging the selected ticker", () => {
    expect(newsFor(news, null).map((a) => a.id)).toEqual(["a", "b", "c"]);
    expect(newsFor(news, "ASML").map((a) => a.id)).toEqual(["b", "c"]);
    expect(newsFor(news, "AMD")).toEqual([]);
    expect(newsFor(news, null, 2).map((a) => a.id)).toEqual(["a", "b"]);
  });
});

describe("messages and formatting", () => {
  test.each([
    [409, "AMZN is already on this team's list."],
    [422, "Enter a valid symbol, e.g. AMZN or BRK.B."],
    [404, "Couldn't find a listed company for AMZN."],
    [500, "Couldn't add AMZN. Try again in a moment."],
  ])("add error %i", (status, message) => {
    expect(addErrorMessage(new ApiError(status, "{}"), "AMZN")).toBe(message);
  });

  test("the two kinds of 403 on add are told apart by the detail", () => {
    const notAllowed = new ApiError(403, '{"detail":"Missing group permission: group.watchlist.edit"}');
    expect(addErrorMessage(notAllowed, "AMZN")).toBe("You can't edit this team's list.");
    const newSymbol = new ApiError(
      403, `{"detail":"AMZN isn't tracked yet, and you can't start tracking new tickers"}`);
    expect(addErrorMessage(newSymbol, "AMZN")).toBe(
      "AMZN isn't tracked yet, and you can't start tracking new tickers.");
    expect(addErrorMessage(new ApiError(403, "not json"), "AMZN")).toBe("You can't edit this team's list.");
  });

  test("the daily cap shows the API's own text, since trying again won't help", () => {
    const capped = new ApiError(
      429, '{"detail":"You can add up to 5 new tickers a day. Try again tomorrow."}');
    expect(addErrorMessage(capped, "AMZN")).toBe("You can add up to 5 new tickers a day. Try again tomorrow.");
    expect(addErrorMessage(new ApiError(429, "{}"), "AMZN")).toBe(
      "You've reached today's limit for adding new tickers. Try again tomorrow.");
  });

  test.each([
    [404, "AMZN can't be restored any more. Add it again instead."],
    [409, "AMZN is already back on this team's list."],
    [500, "Couldn't restore AMZN. Try again in a moment."],
  ])("undo error %i", (status, message) => {
    expect(undoErrorMessage(new ApiError(status, "{}"), "AMZN")).toBe(message);
  });

  test("a network error gets the generic message", () => {
    expect(addErrorMessage(new TypeError("Failed to fetch"), "AMZN")).toBe("Couldn't add AMZN. Try again in a moment.");
  });

  test("formatChange", () => {
    expect(formatChange(0.0184)).toBe("+1.84%");
    expect(formatChange(-0.0037)).toBe("-0.37%");
    expect(formatChange(0)).toBe("+0.00%");
    expect(formatChange(null)).toBe("—");
  });
});
