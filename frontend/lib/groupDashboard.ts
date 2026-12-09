/** Pure helpers for the group dashboard (/groups/[slug]). */

import { ApiError } from "@/lib/apiError";
import type {
  ArticleWithTickers,
  GroupDashboardTicker,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

export type SortKey = "change" | "sentiment";
export type Sort = { key: SortKey; dir: "asc" | "desc" } | null;

const DAY_MS = 24 * 60 * 60 * 1000;

function sortValue(row: GroupDashboardTicker, key: SortKey): number | null {
  return key === "change" ? row.snapshot.change_pct : row.snapshot.sentiment_7d;
}

/** Sorted copy; rows without a value always go last. */
export function sortRows(rows: GroupDashboardTicker[], sort: Sort): GroupDashboardTicker[] {
  if (!sort) return rows;
  const sign = sort.dir === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const va = sortValue(a, sort.key);
    const vb = sortValue(b, sort.key);
    if (va === null && vb === null) return 0;
    if (va === null) return 1;
    if (vb === null) return -1;
    return (va - vb) * sign;
  });
}

/** Header click: none → desc → asc → none. */
export function nextSort(current: Sort, key: SortKey): Sort {
  if (!current || current.key !== key) return { key, dir: "desc" };
  return current.dir === "desc" ? { key, dir: "asc" } : null;
}

export type Kpis = {
  tracked: number;
  avgSentiment: number | null;
  scored: number;
  earningsSoon: GroupDashboardTicker[];
  addedThisWeek: number;
};

export function kpis(rows: GroupDashboardTicker[], now: Date = new Date()): Kpis {
  const scored = rows
    .map((r) => r.snapshot.sentiment_7d)
    .filter((v): v is number => v !== null);
  return {
    tracked: rows.length,
    avgSentiment: scored.length ? scored.reduce((a, v) => a + v, 0) / scored.length : null,
    scored: scored.length,
    earningsSoon: upcomingEarnings(rows, 14),
    addedThisWeek: rows.filter((r) => {
      const t = Date.parse(r.added_at);
      return !Number.isNaN(t) && now.getTime() - t <= 7 * DAY_MS;
    }).length,
  };
}

/** Rows reporting within `days`, soonest first. */
export function upcomingEarnings(rows: GroupDashboardTicker[], days: number): GroupDashboardTicker[] {
  return rows
    .filter((r) => r.snapshot.days_to_earnings !== null && r.snapshot.days_to_earnings <= days)
    .sort((a, b) => (a.snapshot.days_to_earnings ?? 0) - (b.snapshot.days_to_earnings ?? 0));
}

/** The news panel: everything, or only articles that tag the selected ticker. */
export function newsFor(news: ArticleWithTickers[], selected: string | null, limit = 6) {
  return (selected ? news.filter((a) => a.tickers.includes(selected)) : news).slice(0, limit);
}

/** How often the page asks again: the server caches market data for 15 minutes. */
export const REFRESH_MS = 15 * 60 * 1000;

/** The API's `detail` text from an error body, if it has one. */
export function errorDetail(error: ApiError): string | null {
  try {
    const detail = (JSON.parse(error.body) as { detail?: unknown }).detail;
    return typeof detail === "string" ? detail : null;
  } catch {
    return null;
  }
}

/** A message for a failed add, from the API's status and detail. */
export function addErrorMessage(error: unknown, symbol: string): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return `${symbol} is already on this team's list.`;
    if (error.status === 422) return "Enter a valid symbol, e.g. AMZN or BRK.B.";
    if (error.status === 404) return `Couldn't find a listed company for ${symbol}.`;
    if (error.status === 403) {
      // Two different refusals: not allowed to edit this list at all, or allowed
      // to edit it but not to start tracking a symbol nobody tracks yet
      if (errorDetail(error)?.includes("isn't tracked yet")) {
        return `${symbol} isn't tracked yet, and you can't start tracking new tickers.`;
      }
      return "You can't edit this team's list.";
    }
  }
  return `Couldn't add ${symbol}. Try again in a moment.`;
}

/** A message for a failed Undo. */
export function undoErrorMessage(error: unknown, symbol: string): string {
  if (error instanceof ApiError) {
    if (error.status === 404) return `${symbol} can't be restored any more. Add it again instead.`;
    if (error.status === 409) return `${symbol} is already back on this team's list.`;
  }
  return `Couldn't restore ${symbol}. Try again in a moment.`;
}

/** "+1.84%" / "-0.37%" from a fraction; "—" when unknown. */
export function formatChange(fraction: number | null): string {
  if (fraction === null) return "—";
  const pct = fraction * 100;
  return `${pct >= 0 ? "+" : "-"}${Math.abs(pct).toFixed(2)}%`;
}
