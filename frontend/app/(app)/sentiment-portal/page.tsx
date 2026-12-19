"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, BarChart2 } from "lucide-react";
import { ApiError, errorDetail, shouldRetry } from "@/lib/apiError";
import { useSearchSentimentKeyword } from "@/lib/generated/sentiment/sentiment";
import { useListTickers } from "@/lib/generated/tickers/tickers";
import { BlankState, EmptyState, ErrorState } from "@/components/sentiment-portal/EmptyState";
import { DataFreshness, ResultsSkeleton } from "@/components/sentiment-portal/parts";
import { SearchForm } from "@/components/sentiment-portal/SearchForm";
import { SectorResults } from "@/components/sentiment-portal/SectorResults";
import { ThemeResults } from "@/components/sentiment-portal/ThemeResults";
import {
  readSearchState,
  searchHref,
  suggestTicker,
  tickerToOpen,
  type SearchState,
} from "@/components/sentiment-portal/searchState";
import { Skeleton } from "@/components/ui/Skeleton";

function SentimentPortal() {
  const router = useRouter();
  // The search lives in the URL (q, days, conf, mode), so it can be shared and survives refresh
  const state = readSearchState(useSearchParams());
  const { q, days, conf, mode } = state;

  const { data: tickersRes, isLoading: tickersLoading } = useListTickers();
  const tickers = tickersRes?.data ?? [];

  const { data: res, error, isLoading, mutate } = useSearchSentimentKeyword(
    { q, days, min_confidence: conf, mode },
    // A refusal (422) isn't retried: asking again gets the same answer
    { swr: { enabled: q.length > 0, revalidateOnFocus: false, shouldRetryOnError: shouldRetry } },
  );
  const result = res?.status === 200 ? res.data : undefined;
  // Refused, not failed (e.g. a search made only of exclusions): say why, no retry
  const refusal = error instanceof ApiError && error.status === 422 ? errorDetail(error) : null;
  const suggested = q ? suggestTicker(q, tickers) : null;

  function go(next: SearchState, how: "push" | "replace") {
    router[how](searchHref(next), { scroll: false });
  }

  function handleSubmit(query: string) {
    // Only "NVDA" or "$nvda" skips the search; "nvda" or "Nvidia" searches, with a link
    const ticker = tickerToOpen(query, tickers);
    if (ticker) {
      router.push(`/research/${encodeURIComponent(ticker)}`);
      return;
    }
    // A new search starts in auto mode: "search as a topic" applies to one query
    go({ q: query, days, conf, mode: "auto" }, "push");
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="rounded-lg border border-bg-elevated bg-bg-surface p-5">
        <SearchForm
          key={q}
          initialQuery={q}
          days={days}
          conf={conf}
          disabled={tickersLoading}
          onSubmit={handleSubmit}
          // Changing a filter re-runs the current search without adding history entries
          onDaysChange={(d) => go({ ...state, days: d }, "replace")}
          onConfChange={(c) => go({ ...state, conf: c }, "replace")}
        />
      </div>

      {suggested && <TickerChip ticker={suggested} />}

      {!q ? (
        <BlankState days={days} conf={conf} />
      ) : refusal ? (
        <ErrorState message={refusal} />
      ) : error ? (
        <ErrorState onRetry={() => mutate()} />
      ) : isLoading || !result ? (
        <ResultsSkeleton />
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-2">
            <p className="text-sm" style={{ color: "#9ca3af" }}>
              {result.match_type === "sector" ? (
                <>Sector view for <span className="text-white">{result.sector?.sectors.join(", ")}</span></>
              ) : (
                <>
                  <span className="font-mono text-white">{result.total_matches}</span> stored
                  article{result.total_matches === 1 ? "" : "s"} match{" "}
                  <span className="font-mono text-white">&ldquo;{result.query}&rdquo;</span>
                </>
              )}
              {" "}· last <span className="font-mono">{result.days}</span> days (UTC, today included)
            </p>
            {result.match_type === "sector" ? (
              <ModeLink href={searchHref({ ...state, mode: "theme" })}>
                Search &ldquo;{result.query}&rdquo; in article text instead
              </ModeLink>
            ) : mode === "theme" ? (
              <ModeLink href={searchHref({ ...state, mode: "auto" })}>
                Show the sector view instead
              </ModeLink>
            ) : null}
            <DataFreshness key={result.last_updated ?? "never"} lastUpdated={result.last_updated} />
          </div>

          {result.match_type === "sector" ? (
            <SectorResults data={result} />
          ) : result.total_matches === 0 ? (
            <EmptyState q={result.query} days={result.days} />
          ) : (
            <ThemeResults data={result} />
          )}
        </div>
      )}
    </div>
  );
}

/** Shown above the results when q looks like a tracked ticker or company name */
function TickerChip({ ticker }: { ticker: string }) {
  return (
    <Link
      href={`/research/${encodeURIComponent(ticker)}`}
      className="flex w-fit items-center gap-2 rounded-full border border-bg-elevated bg-bg-surface px-3 py-1.5 text-xs transition-colors hover:border-brand hover:text-white"
      style={{ color: "#d1d5db" }}
    >
      <BarChart2 size={13} aria-hidden />
      Go to <span className="font-mono text-white">{ticker}</span> research
      <ArrowRight size={12} aria-hidden />
    </Link>
  );
}

/** Switches between the sector view and a text search for the same query */
function ModeLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      replace
      scroll={false}
      className="w-fit text-xs underline decoration-dotted underline-offset-2 transition-colors hover:text-white"
      style={{ color: "#9ca3af" }}
    >
      {children}
    </Link>
  );
}

function PageFallback() {
  return (
    <div className="flex flex-col gap-6">
      <div className="rounded-lg border border-bg-elevated bg-bg-surface p-5">
        <Skeleton className="mb-3 h-3 w-32" />
        <Skeleton className="h-[46px] w-full" />
      </div>
      <ResultsSkeleton />
    </div>
  );
}

export default function SentimentPortalPage() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-xl font-semibold tracking-tight text-white">Sentiment Portal</h2>
        <p className="text-sm" style={{ color: "#9ca3af" }}>
          Which tracked stocks appear in stored news about a topic, and how a sector&apos;s
          stocks compare.
        </p>
      </div>
      {/* useSearchParams needs a Suspense boundary, or the production build fails */}
      <Suspense fallback={<PageFallback />}>
        <SentimentPortal />
      </Suspense>
    </div>
  );
}
