"use client";

import type { KeywordSearchResponse, SectorTickerRow } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { Figure, PendingChip, Panel, Score, TickerLink } from "./parts";
import { percent, signed } from "./searchState";

const th = "px-3 py-2.5 text-left text-[10px] font-medium uppercase tracking-widest";
const td = "px-3 py-2.5 align-top";

/** A difference (vs sector, 7-day trend): signed, neutral ink, "—" when null */
function Delta({ value }: { value: number | null }) {
  if (value === null) return <span className="font-mono text-sm" style={{ color: "#4b5563" }}>—</span>;
  return <span className="font-mono text-sm" style={{ color: "#f9fafb" }}>{signed(value)}</span>;
}

function SectorTable({ rows }: { rows: SectorTickerRow[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead style={{ color: "#6b7280" }}>
          <tr className="border-b border-bg-elevated">
            <th scope="col" className={`${th} pl-5`}>Stock</th>
            <th scope="col" className={`${th} text-right`}>Articles</th>
            <th scope="col" className={`${th} text-right`}>Mean</th>
            <th scope="col" className={`${th} text-right`}>vs sector</th>
            <th scope="col" className={`${th} text-right`}>7-day trend</th>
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
              <td className={`${td} text-right`}><Figure muted={r.article_count === 0}>{r.article_count}</Figure></td>
              <td className={`${td} text-right`}><Score value={r.mean} /></td>
              <td className={`${td} text-right`}><Delta value={r.vs_sector} /></td>
              <td className={`${td} text-right`}><Delta value={r.trend_7d} /></td>
              <td className={`${td} pr-5 text-right`}>
                {r.avg_confidence === null ? <Figure muted>—</Figure> : <Figure>{percent(r.avg_confidence)}</Figure>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function SectorResults({ data }: { data: KeywordSearchResponse }) {
  const sector = data.sector;
  if (!sector) return null;
  return (
    <div className="flex flex-col gap-4">
      <Panel title="Sector" aside={<span className="font-mono">{data.total_matches} articles</span>}>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
          <div className="flex flex-col">
            <span className="text-lg font-semibold text-white">{sector.sectors.join(", ")}</span>
            <span className="text-[11px]" style={{ color: "#6b7280" }}>
              {sector.sectors.length > 1 ? "yfinance sectors" : "yfinance sector"} of the tracked stocks below
            </span>
          </div>
          {sector.model_label ? (
            <div className="flex items-center gap-3 rounded px-3 py-2" style={{ border: "1px dashed #6b7280" }}>
              <div className="flex flex-col">
                <span className="text-xs" style={{ color: "#d1d5db" }}>
                  Tagged &quot;{sector.model_label}&quot; by the model
                </span>
                <span className="font-mono text-[11px]" style={{ color: "#6b7280" }}>
                  {sector.article_count} article{sector.article_count === 1 ? "" : "s"}
                </span>
              </div>
              <Score value={sector.mean} />
            </div>
          ) : (
            <p className="max-w-sm text-xs" style={{ color: "#6b7280" }}>
              The sentiment model has no label for this sector, so there is no sector-wide score;
              the stocks below are scored on their own news.
            </p>
          )}
        </div>
      </Panel>

      <Panel
        title="Tracked stocks in this sector"
        aside={<span className="font-mono">{data.sector_rows.length}</span>}
        footnote={
          <>
            vs sector = this stock&apos;s mean minus the average of the other stocks&apos; means.
            7-day trend compares the last 7 UTC days (today included) with the 7 before,
            whatever window is selected.
            Descriptive, not a price signal.
          </>
        }
      >
        <SectorTable rows={data.sector_rows} />
      </Panel>
    </div>
  );
}
