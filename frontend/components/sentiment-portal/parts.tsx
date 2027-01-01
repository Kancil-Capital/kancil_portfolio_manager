"use client";

import { useState } from "react";
import Link from "next/link";
import { Clock, TriangleAlert } from "lucide-react";
import { Skeleton } from "@/components/ui/Skeleton";
import { formatRelativeTime, sentimentColor } from "@/lib/formatters";
import type { ArticleSentimentKind } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { formatUtcDateTime, isStale, percent, signed, STALE_AFTER_HOURS } from "./searchState";

// ── Panel ──────────────────────────────────────────────────────────────────────

export function Panel({
  title, aside, children, footnote,
}: {
  title: string;
  aside?: React.ReactNode;
  children: React.ReactNode;
  footnote?: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-bg-elevated bg-bg-surface">
      <header className="flex items-center justify-between gap-3 border-b border-bg-elevated px-5 py-3">
        <h3 className="text-xs font-medium uppercase tracking-widest" style={{ color: "#6b7280" }}>
          {title}
        </h3>
        {aside && <div className="text-[11px]" style={{ color: "#6b7280" }}>{aside}</div>}
      </header>
      {children}
      {footnote && (
        <p className="border-t border-bg-elevated px-5 py-2.5 text-[11px]" style={{ color: "#6b7280" }}>
          {footnote}
        </p>
      )}
    </section>
  );
}

// ── Data freshness ─────────────────────────────────────────────────────────────

/** lastUpdated is the oldest last scrape among ready tickers: every ticker's news is
 *  complete up to then. Render with key={lastUpdated}: the clock is read once per
 *  mount, so new results re-check it. */
export function DataFreshness({ lastUpdated }: { lastUpdated: string | null }) {
  const [stale] = useState(() => isStale(lastUpdated, Date.now()));
  return (
    <div className="flex flex-col gap-2">
      <p className="flex items-center gap-1.5 text-[11px]" style={{ color: "#6b7280" }}>
        <Clock size={11} aria-hidden />
        {lastUpdated ? (
          <>
            Every ticker&apos;s news is up to date as of{" "}
            <span className="font-mono" style={{ color: "#9ca3af" }}>{formatUtcDateTime(lastUpdated)}</span>
          </>
        ) : (
          "No scrape recorded yet"
        )}
      </p>
      {stale && (
        <div
          role="status"
          className="flex items-start gap-2 rounded-lg border px-4 py-2.5 text-xs"
          style={{ borderColor: "#f59e0b55", background: "#f59e0b14", color: "#fcd34d" }}
        >
          <TriangleAlert size={14} className="mt-px shrink-0" aria-hidden />
          <span>
            {lastUpdated
              ? `At least one tracked ticker was last scraped ${formatRelativeTime(lastUpdated)}, more than ${STALE_AFTER_HOURS} hours ago. `
              : "No tracked ticker has been scraped yet. "}
            The daily scrape runs at 22:00 UTC, so recent articles may be missing.
          </span>
        </div>
      )}
    </div>
  );
}

// ── Small pieces ───────────────────────────────────────────────────────────────

export function PendingChip() {
  return (
    <span
      className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider"
      style={{ background: "#8b5cf618", color: "#a78bfa", border: "1px solid #8b5cf630" }}
      title="First scrape still running: this stock's numbers may be incomplete"
    >
      pending
    </span>
  );
}

export function TickerLink({ ticker, name }: { ticker: string; name: string }) {
  return (
    <div className="flex min-w-0 flex-col">
      <Link
        href={`/research/${encodeURIComponent(ticker)}`}
        className="font-mono text-sm font-semibold text-white hover:text-[#93c5fd]"
      >
        {ticker}
      </Link>
      {name !== ticker && (
        <span className="truncate text-[11px]" style={{ color: "#6b7280" }}>
          {name}
        </span>
      )}
    </div>
  );
}

/** A sentiment value in the app's sentiment colours; "—" when there is none */
export function Score({ value, muted = false }: { value: number | null | undefined; muted?: boolean }) {
  if (value === null || value === undefined) {
    return <span className="font-mono text-sm" style={{ color: "#4b5563" }}>—</span>;
  }
  return (
    <span className="font-mono text-sm" style={{ color: muted ? "#6b7280" : sentimentColor(value) }}>
      {signed(value)}
    </span>
  );
}

export function Figure({ children, muted = false }: { children: React.ReactNode; muted?: boolean }) {
  return (
    <span className="font-mono text-sm" style={{ color: muted ? "#4b5563" : "#d1d5db" }}>
      {children}
    </span>
  );
}

/**
 * One sentiment tag on an article. Tracked tickers: solid border, linked to research.
 * Model sector/region labels: dashed border. "other" (untracked or unknown tickers):
 * muted, no border, so it reads as context rather than a result.
 */
export function SentimentTag({
  affected, kind, score, confidence,
}: {
  affected: string;
  kind: ArticleSentimentKind;
  score: number;
  confidence?: number;
}) {
  const label = (
    <>
      <span>{affected}</span>
      <span style={{ color: kind === "other" ? "#6b7280" : sentimentColor(score) }}>{signed(score, 2)}</span>
    </>
  );
  const title = confidence === undefined
    ? undefined
    : `${affected} (${kind === "other" ? "not tracked" : kind}) · sentiment ${signed(score)} · confidence ${percent(confidence)}`;
  const base = "inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 font-mono text-[10px] font-medium";

  if (kind === "ticker") {
    return (
      <Link
        href={`/research/${encodeURIComponent(affected)}`}
        title={title}
        className={`${base} transition-colors hover:border-brand`}
        style={{ color: "#93c5fd", background: "#1e3a8a55", border: "1px solid #3b82f680" }}
      >
        {label}
      </Link>
    );
  }
  if (kind === "sector" || kind === "region") {
    return (
      <span
        title={title}
        className={base}
        style={{ color: "#d1d5db", border: "1px dashed #6b7280" }}
      >
        {label}
      </span>
    );
  }
  return (
    <span title={title} className={base} style={{ color: "#6b7280", border: "1px solid transparent" }}>
      {label}
    </span>
  );
}

// ── Loading ────────────────────────────────────────────────────────────────────

export function ResultsSkeleton() {
  return (
    <div className="flex flex-col gap-4" aria-busy aria-label="Loading results">
      <Skeleton className="h-4 w-72" />
      <div className="rounded-lg border border-bg-elevated bg-bg-surface p-5">
        <Skeleton className="mb-4 h-3 w-40" />
        <Skeleton className="h-20 w-full" />
      </div>
      <div className="rounded-lg border border-bg-elevated bg-bg-surface p-5">
        <Skeleton className="mb-5 h-3 w-32" />
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="mb-4 flex items-center gap-6">
            <Skeleton className="h-4 w-16" />
            <Skeleton className="h-4 w-10" />
            <Skeleton className="h-4 w-14" />
            <Skeleton className="h-4 w-14" />
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-4 w-10" />
          </div>
        ))}
      </div>
      <div className="rounded-lg border border-bg-elevated bg-bg-surface p-5">
        <Skeleton className="mb-5 h-3 w-24" />
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="mb-5">
            <Skeleton className="mb-2 h-4 w-3/4" />
            <Skeleton className="h-3 w-1/2" />
          </div>
        ))}
      </div>
    </div>
  );
}
