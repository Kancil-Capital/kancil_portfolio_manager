"use client";

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useSearchSentimentKeyword } from "@/lib/generated/sentiment/sentiment";
import { useListTickers } from "@/lib/generated/tickers/tickers";
import { BlankState, EmptyState, ErrorState } from "@/components/keyword-search/EmptyState";
import { DataFreshness, ResultsSkeleton } from "@/components/keyword-search/parts";
import { SearchForm } from "@/components/keyword-search/SearchForm";
import { SectorResults } from "@/components/keyword-search/SectorResults";
import { ThemeResults } from "@/components/keyword-search/ThemeResults";
import {
  findTicker,
  readSearchState,
  searchHref,
  type SearchState,
} from "@/components/keyword-search/searchState";
import { Skeleton } from "@/components/ui/Skeleton";

function KeywordSearch() {
  const router = useRouter();
  // The search lives in the URL (q, days, conf), so it can be shared and survives refresh
  const state = readSearchState(useSearchParams());
  const { q, days, conf } = state;

  const { data: tickersRes, isLoading: tickersLoading } = useListTickers();
  const tickers = tickersRes?.data ?? [];

  const { data: res, error, isLoading, mutate } = useSearchSentimentKeyword(
    { q, days, min_confidence: conf },
    { swr: { enabled: q.length > 0, revalidateOnFocus: false } },
  );
  const result = res?.status === 200 ? res.data : undefined;

  function go(next: SearchState, how: "push" | "replace") {
    router[how](searchHref(next), { scroll: false });
  }

  function handleSubmit(query: string) {
    // A tracked ticker or company name goes straight to its research page: no search
    const ticker = findTicker(query, tickers);
    if (ticker) {
      router.push(`/research/${encodeURIComponent(ticker)}`);
      return;
    }
    go({ q: query, days, conf }, "push");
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

      {!q ? (
        <BlankState days={days} conf={conf} />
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
              {" "}· last <span className="font-mono">{result.days}</span> days
            </p>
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

export default function KeywordSearchPage() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-xl font-semibold tracking-tight text-white">Keyword Search</h2>
        <p className="text-sm" style={{ color: "#9ca3af" }}>
          Which tracked stocks appear in stored news about a topic, and how a sector&apos;s
          stocks compare.
        </p>
      </div>
      {/* useSearchParams needs a Suspense boundary, or the production build fails */}
      <Suspense fallback={<PageFallback />}>
        <KeywordSearch />
      </Suspense>
    </div>
  );
}
