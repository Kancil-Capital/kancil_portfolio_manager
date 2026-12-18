// Pure logic for the Sentiment Portal page: which queries open a research page, and
// how the search is kept in the URL. No React here, so it can be unit-tested.

import type {
  SearchSentimentKeywordDays,
  SearchSentimentKeywordMode,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

export const DAY_OPTIONS = [7, 30, 90] as const satisfies readonly SearchSentimentKeywordDays[];
export const DEFAULT_DAYS: SearchSentimentKeywordDays = 30;

// "All" is the backend default: the pipeline never stores tags below 0.25
export const CONFIDENCE_OPTIONS = [
  { value: 0.25, label: "All" },
  { value: 0.5, label: "≥0.50" },
  { value: 0.75, label: "≥0.75" },
] as const;
export const DEFAULT_CONFIDENCE = 0.25;

export interface SearchState {
  q: string;
  days: SearchSentimentKeywordDays;
  conf: number;
  /** "theme" searches article text even when q names a sector exactly */
  mode: SearchSentimentKeywordMode;
}

interface TickerLike {
  ticker: string;
  name: string;
  status: string;
}

/** Read q/days/conf/mode from the URL; anything missing or not an offered option
 *  falls back to the default, so a hand-edited link can't send an invalid request. */
export function readSearchState(params: { get(name: string): string | null }): SearchState {
  const q = (params.get("q") ?? "").trim().slice(0, 100);
  const days = Number(params.get("days"));
  const conf = Number(params.get("conf"));
  return {
    q,
    days: (DAY_OPTIONS as readonly number[]).includes(days)
      ? (days as SearchSentimentKeywordDays)
      : DEFAULT_DAYS,
    conf: CONFIDENCE_OPTIONS.some((o) => o.value === conf) ? conf : DEFAULT_CONFIDENCE,
    mode: params.get("mode") === "theme" ? "theme" : "auto",
  };
}

export function searchHref(state: SearchState): string {
  const params = new URLSearchParams({
    q: state.q,
    days: String(state.days),
    conf: String(state.conf),
  });
  // Left out when "auto", the default, so ordinary links stay short
  if (state.mode === "theme") params.set("mode", "theme");
  return `/sentiment-portal?${params}`;
}

// Words that end company names but that nobody types when searching for one
const NAME_SUFFIXES = new Set([
  "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited",
  "plc", "holding", "holdings", "group", "nv", "sa", "ag", "se", "llc", "lp",
]);

/** "ASML Holding N.V." → ["asml"]; "Micron Technology, Inc." → ["micron", "technology"] */
export function nameWords(name: string): string[] {
  const words = name
    .toLowerCase()
    .replace(/\./g, "")
    .split(/[^a-z0-9&]+/)
    .filter(Boolean);
  while (words.length > 1 && NAME_SUFFIXES.has(words[words.length - 1])) words.pop();
  return words;
}

function trackedOnly(tickers: readonly TickerLike[]): TickerLike[] {
  return tickers.filter((t) => t.status !== "untracked");
}

/**
 * The tracked ticker to open instead of searching, or null to search stored news.
 * Only an unmistakable ticker opens a research page: q is a tracked ticker typed in
 * capitals ("NVDA"), or any case after a "$" ("$nvda"). Lower case ("ai", "on") and
 * company names are searched as topics; suggestTicker offers the research page then.
 * Untracked tickers don't count: the backend leaves them out of results too.
 */
export function tickerToOpen(q: string, tickers: readonly TickerLike[]): string | null {
  const query = q.trim();
  const cashtag = query.startsWith("$");
  const symbol = (cashtag ? query.slice(1) : query).trim();
  if (!symbol) return null;
  const match = trackedOnly(tickers).find((t) =>
    cashtag ? t.ticker.toUpperCase() === symbol.toUpperCase() : t.ticker === symbol,
  );
  return match?.ticker ?? null;
}

/**
 * A tracked ticker q probably means, offered as a "Go to … research" link above the
 * results, or null:
 * - q is a tracked ticker in any case ("nvda", "ai");
 * - or q's words (3+ letters in all) start exactly one tracked company's name,
 *   word by word: "nvidia" and "micron" match, "tech" doesn't match "Micron Technology".
 */
export function suggestTicker(q: string, tickers: readonly TickerLike[]): string | null {
  const query = q.trim();
  if (!query) return null;
  const tracked = trackedOnly(tickers);

  const symbol = query.replace(/^\$/, "").toUpperCase();
  const exact = tracked.find((t) => t.ticker.toUpperCase() === symbol);
  if (exact) return exact.ticker;

  const words = nameWords(query);
  if (words.join("").length < 3) return null;
  const matches = new Set(
    tracked
      .filter((t) => {
        const name = nameWords(t.name);
        return words.length <= name.length && words.every((w, i) => name[i] === w);
      })
      .map((t) => t.ticker),
  );
  return matches.size === 1 ? [...matches][0] : null;
}

// ── Display helpers ───────────────────────────────────────────────────────────

const UTC_DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const UTC_DATETIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric",
  hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC",
});

/** "2026-11-24" (a UTC date from the backend) → "Nov 24" */
export function formatUtcDay(date: string): string {
  return UTC_DAY.format(new Date(`${date}T00:00:00Z`));
}

/** ISO timestamp → "29 Nov 2026, 13:53 UTC". Built from parts: newer ICU versions
 *  join en-GB date and time with " at " instead of ", " */
export function formatUtcDateTime(iso: string): string {
  const p = Object.fromEntries(UTC_DATETIME.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return `${p.day} ${p.month} ${p.year}, ${p.hour}:${p.minute} UTC`;
}

export const STALE_AFTER_HOURS = 26;

/** lastUpdated is the oldest ready ticker's last scrape. The daily scrape runs every
 *  24h, so more than 26h since then means some ticker missed a run. */
export function isStale(lastUpdated: string | null, now: number): boolean {
  if (!lastUpdated) return true;
  return now - new Date(lastUpdated).getTime() > STALE_AFTER_HOURS * 3600 * 1000;
}

export function signed(value: number, digits = 3): string {
  return (value >= 0 ? "+" : "−") + Math.abs(value).toFixed(digits);
}

export function percent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

/** A gap is shown greyed, as "few articles", when either side rests on under 3 */
export const FEW_ARTICLES = 3;
export function isThinGap(matchCount: number, otherNewsCount: number): boolean {
  return matchCount < FEW_ARTICLES || otherNewsCount < FEW_ARTICLES;
}
