"use client";

import { useState } from "react";
import { Search } from "lucide-react";
import type { SearchSentimentKeywordDays } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { CONFIDENCE_OPTIONS, DAY_OPTIONS } from "./searchState";

interface Props {
  initialQuery: string;
  days: SearchSentimentKeywordDays;
  conf: number;
  /** Tickers still loading: submitting now couldn't tell a ticker from a topic */
  disabled: boolean;
  onSubmit: (q: string) => void;
  onDaysChange: (days: SearchSentimentKeywordDays) => void;
  onConfChange: (conf: number) => void;
}

const selectClass =
  "h-[46px] rounded-lg border bg-bg-surface px-3 font-mono text-sm text-white outline-none " +
  "border-bg-elevated focus:border-brand";

export function SearchForm({
  initialQuery, days, conf, disabled, onSubmit, onDaysChange, onConfChange,
}: Props) {
  // Remounted (via key) when the URL's q changes, so Back/Forward refill the box
  const [query, setQuery] = useState(initialQuery);
  const trimmed = query.trim();

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (trimmed && !disabled) onSubmit(trimmed);
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3" role="search">
      <label
        htmlFor="sentiment-portal-q"
        className="text-xs font-medium uppercase tracking-widest"
        style={{ color: "#6b7280" }}
      >
        Search stored news
      </label>

      <div className="flex flex-wrap items-end gap-3">
        <div
          className="flex min-w-[280px] flex-1 items-center gap-2 rounded-lg border border-bg-elevated bg-bg-surface px-4 transition-colors focus-within:border-brand"
        >
          <Search size={14} style={{ color: "#6b7280" }} aria-hidden />
          <input
            id="sentiment-portal-q"
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. NVDA, Technology, export controls"
            maxLength={100}
            autoComplete="off"
            className="h-[44px] flex-1 bg-transparent text-sm text-white outline-none placeholder:text-[#4b5563]"
            aria-describedby="sentiment-portal-help"
            autoFocus={!initialQuery}
          />
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="sentiment-portal-days" className="text-[10px] uppercase tracking-widest" style={{ color: "#6b7280" }}>
            Window
          </label>
          <select
            id="sentiment-portal-days"
            value={days}
            onChange={(e) => onDaysChange(Number(e.target.value) as SearchSentimentKeywordDays)}
            className={selectClass}
          >
            {DAY_OPTIONS.map((d) => (
              <option key={d} value={d}>
                {d} days
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="sentiment-portal-conf" className="text-[10px] uppercase tracking-widest" style={{ color: "#6b7280" }}>
            Confidence
          </label>
          <select
            id="sentiment-portal-conf"
            value={conf}
            onChange={(e) => onConfChange(Number(e.target.value))}
            className={selectClass}
            aria-describedby="sentiment-portal-conf-help"
          >
            {CONFIDENCE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>

        <button
          type="submit"
          disabled={!trimmed || disabled}
          className="h-[46px] rounded-lg bg-brand px-5 text-sm font-medium text-white transition-opacity disabled:opacity-40"
        >
          Search
        </button>
      </div>

      <div className="flex flex-col gap-1 text-[11px]" style={{ color: "#6b7280" }}>
        <p id="sentiment-portal-help">
          Use <span className="font-mono" style={{ color: "#9ca3af" }}>&quot;quotes&quot;</span> for an
          exact phrase and <span className="font-mono" style={{ color: "#9ca3af" }}>-word</span> to
          exclude, e.g. <span className="font-mono" style={{ color: "#9ca3af" }}>&quot;AI chips&quot; -nvidia</span>.
          A tracked ticker in capitals (<span className="font-mono" style={{ color: "#9ca3af" }}>NVDA</span>)
          or with <span className="font-mono" style={{ color: "#9ca3af" }}>$</span> opens its research page;
          an exact sector name (<span className="font-mono" style={{ color: "#9ca3af" }}>Technology</span>)
          shows the sector.
        </p>
        <p id="sentiment-portal-conf-help">
          Confidence filters the sentiment tags behind the numbers, not which articles match.
          Sector and region tags rarely pass 0.50, so stricter settings mostly keep ticker tags.
        </p>
      </div>
    </form>
  );
}
