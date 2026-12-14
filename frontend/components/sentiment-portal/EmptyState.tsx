"use client";

import Link from "next/link";
import { SearchX, TextSearch } from "lucide-react";
import { searchHref, type SearchState } from "./searchState";

const EXAMPLES = ["export controls", "Technology", "tariff", '"AI chips" -nvidia'];

function Frame({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-bg-elevated bg-bg-surface px-6 py-12 text-center">
      <div style={{ color: "#4b5563" }}>{icon}</div>
      {children}
    </div>
  );
}

/** Before any search: what the page does, with a few examples to click */
export function BlankState({ days, conf }: Pick<SearchState, "days" | "conf">) {
  return (
    <Frame icon={<TextSearch size={24} aria-hidden />}>
      <p className="max-w-md text-sm" style={{ color: "#9ca3af" }}>
        Search the news already collected for tracked stocks: a topic shows which stocks
        appear in it and how their sentiment there compares with the rest of their news; a
        sector shows its stocks side by side.
      </p>
      <div className="flex flex-wrap justify-center gap-2">
        {EXAMPLES.map((q) => (
          <Link
            key={q}
            href={searchHref({ q, days, conf, mode: "auto" })}
            className="rounded border border-bg-elevated px-2.5 py-1 font-mono text-xs transition-colors hover:border-brand hover:text-white"
            style={{ color: "#9ca3af" }}
          >
            {q}
          </Link>
        ))}
      </div>
    </Frame>
  );
}

/** A search that matched nothing */
export function EmptyState({ q, days }: { q: string; days: number }) {
  return (
    <Frame icon={<SearchX size={24} aria-hidden />}>
      <p className="text-sm text-white">
        No stored news matches <span className="font-mono">&ldquo;{q}&rdquo;</span> in the last {days} days.
      </p>
      <p className="max-w-md text-xs" style={{ color: "#6b7280" }}>
        Search covers news already collected for tracked tickers, sectors and regions; it
        isn&apos;t a web search. Try a broader word, drop the quotes, or pick a longer window.
      </p>
    </Frame>
  );
}

/** The request failed (onRetry), or was refused with a reason to show (message) */
export function ErrorState({ onRetry, message }: { onRetry?: () => void; message?: string }) {
  return (
    <div
      role="alert"
      className="flex flex-col items-center gap-3 rounded-lg border px-6 py-10 text-center"
      style={{ borderColor: "#ef444455", background: "#ef444410" }}
    >
      <p className="text-sm" style={{ color: "#fca5a5" }}>
        {message ?? (
          <>
            The search couldn&apos;t be completed. Check your connection and try again; if it
            keeps failing, sign out and back in.
          </>
        )}
      </p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="rounded border px-3 py-1.5 text-xs text-white transition-colors hover:border-white"
          style={{ borderColor: "#ef444480" }}
        >
          Try again
        </button>
      )}
    </div>
  );
}
