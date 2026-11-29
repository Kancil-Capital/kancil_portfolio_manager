/** Pure helpers for the fund overview (/overview) and read-only View-as. */

import type {
  Overview,
  OverviewTeam,
  OverviewTicker,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

export type OverviewKpis = {
  teams: number;
  leads: number;
  analysts: number;
  uniqueTickers: number;
  pairs: number;
  addedThisWeek: number;
  earningsSoon: OverviewTicker[];
};

export function overviewKpis(o: Overview): OverviewKpis {
  const members = o.teams.flatMap((t) => t.members);
  return {
    teams: o.teams.length,
    leads: members.filter((m) => m.role === "pm").length,
    analysts: members.filter((m) => m.role === "analyst").length,
    uniqueTickers: o.tickers.length,
    pairs: o.tickers.reduce((n, t) => n + t.teams.length, 0),
    addedThisWeek: o.teams.reduce((n, t) => n + t.added_this_week, 0),
    earningsSoon: o.tickers
      .filter((t) => t.snapshot.days_to_earnings !== null && t.snapshot.days_to_earnings <= 14)
      .sort((a, b) => (a.snapshot.days_to_earnings ?? 0) - (b.snapshot.days_to_earnings ?? 0)),
  };
}

/** Lead Analysts and analysts by email, for the team table. */
export function roster(team: OverviewTeam): { leads: string[]; analysts: string[] } {
  return {
    leads: team.members.filter((m) => m.role === "pm").map((m) => m.email ?? "—"),
    analysts: team.members.filter((m) => m.role === "analyst").map((m) => m.email ?? "—"),
  };
}

/** Tickers tracked by one team (by slug), or all of them. */
export function tickersFor(tickers: OverviewTicker[], slug: string | null): OverviewTicker[] {
  return slug ? tickers.filter((t) => t.teams.includes(slug)) : tickers;
}

export function teamBySlug(o: Overview | undefined, slug: string): OverviewTeam | undefined {
  return o?.teams.find((t) => t.slug === slug);
}

/** Team names for a ticker's "Tracked by" cell, in the overview's team order. */
export function teamNames(o: Overview, slugs: string[]): string {
  const names = new Map(o.teams.map((t) => [t.slug, t.name]));
  return slugs.map((s) => names.get(s) ?? s).join(", ");
}
