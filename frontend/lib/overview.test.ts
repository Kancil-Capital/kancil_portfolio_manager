import { describe, expect, test } from "bun:test";

import { overviewKpis, roster, teamNames, tickersFor } from "@/lib/overview";
import type { Overview, OverviewTicker } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

const ticker = (symbol: string, teams: string[], daysToEarnings: number | null): OverviewTicker => ({
  ticker: symbol,
  name: symbol,
  teams,
  snapshot: { price: 1, change_pct: 0, sentiment_7d: 0, next_earnings: null, days_to_earnings: daysToEarnings },
});

const O: Overview = {
  teams: [
    {
      id: "a", slug: "alpha", name: "Alpha", tracked: 2, added_this_week: 1, last_activity: null,
      members: [
        { user_id: "1", email: "pm@kancil.test", role: "pm" },
        { user_id: "2", email: "analyst@kancil.test", role: "analyst" },
      ],
    },
    {
      id: "b", slug: "beta", name: "Beta", tracked: 2, added_this_week: 2, last_activity: null,
      members: [{ user_id: "3", email: "analyst2@kancil.test", role: "analyst" }],
    },
    { id: "c", slug: "gamma", name: "Gamma", tracked: 0, added_this_week: 0, last_activity: null, members: [] },
  ],
  tickers: [ticker("NVDA", ["alpha", "beta"], 20), ticker("AAPL", ["beta"], 3), ticker("ASML", ["alpha"], 12)],
};

describe("overviewKpis", () => {
  test("a person in two teams counts once", () => {
    const twice: Overview = {
      ...O,
      teams: [O.teams[0], { ...O.teams[1], members: [...O.teams[1].members, O.teams[0].members[1]] }],
    };
    expect(overviewKpis(twice).analysts).toBe(2);   // analyst@ is in Alpha and Beta
  });

  test("counts teams, people, tickers and pairs", () => {
    const k = overviewKpis(O);
    expect([k.teams, k.leads, k.analysts]).toEqual([3, 1, 2]);
    expect([k.uniqueTickers, k.pairs, k.addedThisWeek]).toEqual([3, 4, 3]);
  });

  test("earnings in 14 days, soonest first", () => {
    expect(overviewKpis(O).earningsSoon.map((t) => t.ticker)).toEqual(["AAPL", "ASML"]);
  });

  test("an empty fund", () => {
    expect(overviewKpis({ teams: [], tickers: [] })).toEqual({
      teams: 0, leads: 0, analysts: 0, uniqueTickers: 0, pairs: 0, addedThisWeek: 0, earningsSoon: [],
    });
  });
});

describe("teams and tickers", () => {
  test("roster splits Lead Analysts from analysts", () => {
    expect(roster(O.teams[0])).toEqual({ leads: ["pm@kancil.test"], analysts: ["analyst@kancil.test"] });
    expect(roster(O.teams[2])).toEqual({ leads: [], analysts: [] });
  });

  test("tickersFor filters by team", () => {
    expect(tickersFor(O.tickers, null).map((t) => t.ticker)).toEqual(["NVDA", "AAPL", "ASML"]);
    expect(tickersFor(O.tickers, "alpha").map((t) => t.ticker)).toEqual(["NVDA", "ASML"]);
    expect(tickersFor(O.tickers, "gamma")).toEqual([]);
  });

  test("teamNames shows names, falling back to the slug", () => {
    expect(teamNames(O, ["alpha", "beta"])).toBe("Alpha, Beta");
    expect(teamNames(O, ["zeta"])).toBe("zeta");
  });
});
