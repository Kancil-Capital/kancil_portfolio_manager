"use client";

import { ExternalLink, Heading } from "lucide-react";
import { formatRelativeTime } from "@/lib/formatters";
import type {
  ArticleHit,
  KeywordSearchResponse,
  RelatedEntity,
  ThemeTickerRow,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { DailyStrip } from "./DailyStrip";
import { Figure, PendingChip, Panel, Score, SentimentTag, TickerLink } from "./parts";
import { isThinGap, percent, signed } from "./searchState";

const th = "px-3 py-2.5 text-left text-[10px] font-medium uppercase tracking-widest";
const td = "px-3 py-2.5 align-top";

// ── Stocks ─────────────────────────────────────────────────────────────────────

function Gap({ row }: { row: ThemeTickerRow }) {
  if (row.gap === null) {
    return <span className="font-mono text-sm" style={{ color: "#4b5563" }} title="No other news in this window to compare with">—</span>;
  }
  const thin = isThinGap(row.match_count, row.other_news_count);
  return (
    <div className="flex flex-col">
      <span className="font-mono text-sm" style={{ color: thin ? "#6b7280" : "#f9fafb" }}>
        {signed(row.gap)}
        <span className="ml-1.5 text-[11px]" style={{ color: "#6b7280" }}>n={row.match_count}</span>
      </span>
      {thin && (
        <span className="text-[10px] uppercase tracking-wider" style={{ color: "#6b7280" }}>
          few articles
        </span>
      )}
    </div>
  );
}

function StocksTable({ rows }: { rows: ThemeTickerRow[] }) {
  if (rows.length === 0) {
    return (
      <p className="px-5 py-6 text-sm" style={{ color: "#6b7280" }}>
        None of the matching articles carry a tag for a tracked stock at this confidence.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead style={{ color: "#6b7280" }}>
          <tr className="border-b border-bg-elevated">
            <th scope="col" className={`${th} pl-5`}>Stock</th>
            <th scope="col" className={`${th} text-right`}>Matches</th>
            <th scope="col" className={`${th} text-right`}>In topic</th>
            <th scope="col" className={`${th} text-right`}>Rest of news</th>
            <th scope="col" className={`${th} text-right`}>Gap</th>
            <th scope="col" className={`${th} pr-5 text-right`}>Avg conf</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.ticker} className="border-b border-bg-elevated/60 last:border-0">
              <td className={`${td} pl-5`}>
                <div className="flex items-start gap-2">
                  <TickerLink ticker={r.ticker} name={r.name} />
                  {r.pending && <PendingChip />}
                </div>
              </td>
              <td className={`${td} text-right`}><Figure>{r.match_count}</Figure></td>
              <td className={`${td} text-right`}><Score value={r.mean_in_matches} /></td>
              <td className={`${td} text-right`}>
                <div className="flex flex-col items-end">
                  <Score value={r.mean_in_other_news} />
                  <span className="font-mono text-[11px]" style={{ color: "#6b7280" }}>
                    n={r.other_news_count}
                  </span>
                </div>
              </td>
              <td className={`${td} text-right`}><div className="flex justify-end"><Gap row={r} /></div></td>
              <td className={`${td} pr-5 text-right`}><Figure>{percent(r.avg_confidence)}</Figure></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── Related sectors and regions ────────────────────────────────────────────────

function RelatedTags({ related }: { related: RelatedEntity[] }) {
  if (related.length === 0) {
    return (
      <p className="px-5 py-4 text-sm" style={{ color: "#6b7280" }}>
        No sector or region tags at this confidence.
      </p>
    );
  }
  return (
    <ul className="flex flex-wrap gap-2 px-5 py-4">
      {related.map((r) => (
        <li
          key={r.name}
          className="flex items-center gap-2 rounded px-2.5 py-1.5 text-xs"
          style={{ border: "1px dashed #6b7280", color: "#d1d5db" }}
          title={`${r.name} (${r.kind}): ${r.match_count} matching articles, mean sentiment ${signed(r.mean)}`}
        >
          <span>{r.name}</span>
          <span className="text-[10px] uppercase tracking-wider" style={{ color: "#6b7280" }}>{r.kind}</span>
          <span className="font-mono" style={{ color: "#9ca3af" }}>{r.match_count}</span>
          <Score value={r.mean} />
        </li>
      ))}
    </ul>
  );
}

// ── Articles ───────────────────────────────────────────────────────────────────

function ArticleRow({ article, minConfidence }: { article: ArticleHit; minConfidence: number }) {
  return (
    <li className="group px-5 py-3.5 transition-colors hover:bg-[#374151]/20">
      <div className="flex items-start justify-between gap-3">
        <a
          href={article.url}
          target="_blank"
          rel="noopener noreferrer"
          className="line-clamp-2 text-sm font-medium leading-snug text-white transition-colors hover:text-[#93c5fd]"
        >
          {article.title}
        </a>
        <ExternalLink size={12} className="mt-0.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-40" style={{ color: "#9ca3af" }} aria-hidden />
      </div>
      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px]">
        <span className="font-medium text-brand">{article.source}</span>
        <span style={{ color: "#374151" }}>·</span>
        <time dateTime={article.timestamp} style={{ color: "#6b7280" }} title={article.timestamp}>
          {formatRelativeTime(article.timestamp)}
        </time>
        {article.title_match && (
          <span className="inline-flex items-center gap-1" style={{ color: "#9ca3af" }} title="The search matches the headline">
            <Heading size={10} aria-hidden /> in headline
          </span>
        )}
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {article.sentiments.length === 0 ? (
          <span className="text-[11px]" style={{ color: "#4b5563" }}>
            No tags at confidence ≥{minConfidence.toFixed(2)}
          </span>
        ) : (
          article.sentiments.map((s) => <SentimentTag key={s.affected} {...s} />)
        )}
      </div>
    </li>
  );
}

// ── Theme view ─────────────────────────────────────────────────────────────────

export function ThemeResults({ data }: { data: KeywordSearchResponse }) {
  const shown = data.articles.length;
  return (
    <div className="flex flex-col gap-4">
      <Panel title="Matching articles per day" aside={<span className="font-mono">{data.total_matches} total</span>}>
        <DailyStrip daily={data.daily} />
      </Panel>

      <Panel
        title="Tracked stocks in these articles"
        aside={<span className="font-mono">{data.tickers.length}</span>}
        footnote={
          <>
            Gap = mean sentiment in matching articles minus the rest of the stock&apos;s news, same
            window and confidence. Descriptive, not a price signal. Greyed as &quot;few articles&quot;
            when either side has fewer than 3.
          </>
        }
      >
        <StocksTable rows={data.tickers} />
      </Panel>

      <Panel title="Related sectors and regions">
        <RelatedTags related={data.related} />
      </Panel>

      <Panel
        title="Articles"
        aside={
          <span className="font-mono">
            {shown < data.total_matches ? `top ${shown} of ${data.total_matches}` : shown}
          </span>
        }
        footnote="Headline matches first, then by relevance, then newest. Tags: solid = tracked stock, dashed = sector or region, grey = not tracked."
      >
        <ul className="divide-y divide-bg-elevated">
          {data.articles.map((a) => (
            <ArticleRow key={a.id} article={a} minConfidence={data.min_confidence} />
          ))}
        </ul>
      </Panel>
    </div>
  );
}
