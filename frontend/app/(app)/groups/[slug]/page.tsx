"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Eye, Trash2 } from "lucide-react";

import { useMe } from "@/hooks/useMe";
import { hasGroupPermission, hasPermission } from "@/lib/access";
import { isForbidden } from "@/lib/apiError";
import {
  addErrorMessage,
  formatChange,
  REFRESH_MS,
  undoErrorMessage,
  kpis,
  newsFor,
  nextSort,
  sortRows,
  upcomingEarnings,
  type Sort,
  type SortKey,
} from "@/lib/groupDashboard";
import { formatEarningsDate, formatRelativeTime, formatSentiment, sentimentColor } from "@/lib/formatters";
import {
  addGroupTicker,
  removeGroupTicker,
  restoreGroupTicker,
  useGetGroupDashboard,
  useListGroups,
} from "@/lib/generated/groups/groups";
import type { GroupDashboardTicker } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { PageSkeleton } from "@/components/access/RequirePermission";
import { AccessCheckFailed, Forbidden } from "@/components/access/Forbidden";
import { Skeleton } from "@/components/ui/Skeleton";

const mono = { fontFamily: "var(--font-jetbrains-mono)" };
const panel = { background: "#1f2937", borderColor: "#374151" };
const muted = { color: "#9ca3af" };
const tone = (v: number | null) =>
  v === null ? "#9ca3af" : v > 0 ? "#34d399" : v < 0 ? "#f87171" : "#d1d5db";

/** A team's dashboard. PMs and analysts both edit the list; admins see any
 * team read-only (View-as). The backend enforces both. */
export default function GroupPage() {
  const { slug } = useParams<{ slug: string }>();
  const { me, isLoading, error } = useMe();

  if (isLoading) return <PageSkeleton />;
  if (error || !me) return <AccessCheckFailed />;

  const group = me.groups.find((g) => g.slug === slug);
  if (group) {
    return (
      <GroupDashboard
        group={group}
        canEdit={hasGroupPermission(me, group.id, "group.watchlist.edit")}
      />
    );
  }
  if (hasPermission(me, "groups.read_all")) return <ViewAs slug={slug} />;
  return <Forbidden />;
}

/** Read-only View-as for a team the user isn't in (groups.read_all). No role to
 * pick: viewing someone else's team is always read-only (CTO, 22 Nov). */
function ViewAs({ slug }: { slug: string }) {
  // Just the team list (same groups.read_all as the page), not the fund overview
  // with its market data
  const { data, error, isLoading } = useListGroups({ swr: { revalidateOnFocus: false } });
  if (isLoading) return <PageSkeleton />;
  if (error) return isForbidden(error) ? <Forbidden /> : <AccessCheckFailed />;
  const team = data?.status === 200 ? data.data.find((g) => g.slug === slug) : undefined;
  if (!team) {
    return <Forbidden title="No team with that name" detail="It may have been renamed or removed. Pick a team from the fund overview." />;
  }
  return <GroupDashboard group={team} canEdit={false} viewAs />;
}

type GroupRef = { id: string; name: string };

function GroupDashboard({ group, canEdit, viewAs = false }: { group: GroupRef; canEdit: boolean; viewAs?: boolean }) {
  // The server caches market data for 15 minutes, so that's how often it's worth asking
  const { data, error, isLoading, mutate } = useGetGroupDashboard(group.id, {
    swr: { revalidateOnFocus: false, refreshInterval: REFRESH_MS },
  });
  const [sort, setSort] = useState<Sort>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [addError, setAddError] = useState("");
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);

  // A failed refresh keeps the page you're looking at; only a failed first load replaces it
  if (error && !data) return isForbidden(error) ? <Forbidden /> : <AccessCheckFailed />;

  // fetcher throws on non-2xx, so a response here is the 200 one
  const dashboard = data?.status === 200 ? data.data : undefined;
  const rows = dashboard?.tickers ?? [];
  const news = dashboard?.news ?? [];
  const k = kpis(rows);

  async function add(symbol: string) {
    const ticker = symbol.trim().toUpperCase();
    if (!ticker) return;
    setBusy(true);
    setAddError("");
    try {
      await addGroupTicker(group.id, { ticker });
      setDraft("");
      await mutate();
    } catch (e) {
      setAddError(addErrorMessage(e, ticker));
    } finally {
      setBusy(false);
    }
  }

  async function remove(ticker: string) {
    setBusy(true);
    setAddError("");
    setConfirming(null);
    try {
      await removeGroupTicker(group.id, ticker);
      setUndo(ticker);
      if (selected === ticker) setSelected(null);
      await mutate();
    } catch {
      setAddError(`Couldn't remove ${ticker}. Try again in a moment.`);
    } finally {
      setBusy(false);
    }
  }

  // Puts the ticker back as it was, with its original "Added by" and date
  async function undoRemove(ticker: string) {
    setBusy(true);
    setAddError("");
    try {
      await restoreGroupTicker(group.id, ticker);
      setUndo(null);
      await mutate();
    } catch (e) {
      setAddError(undoErrorMessage(e, ticker));
      setUndo(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      {viewAs && (
        <div
          role="note"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border py-2 pl-4 pr-2 text-sm"
          style={{ background: "#78350f", borderColor: "#f59e0b", color: "#fef3c7" }}
        >
          <span className="flex items-center gap-2">
            <Eye size={16} aria-hidden="true" />
            Viewing Team {group.name}, read-only. Edit controls are hidden and the server refuses changes.
          </span>
          <Link
            href="/overview"
            className="flex h-10 items-center rounded-md border px-3"
            style={{ borderColor: "#fcd34d", color: "#fef3c7" }}
          >
            Back to overview
          </Link>
        </div>
      )}

      <header className="flex flex-col gap-1">
        <span className="text-xs uppercase tracking-widest" style={muted}>
          Team {group.name}
        </span>
        <h1 className="text-2xl font-semibold text-white">{group.name} investment list</h1>
      </header>

      {error && data && (
        <div role="alert" className="rounded-md border px-4 py-2 text-sm" style={{ ...panel, color: "#fca5a5" }}>
          Couldn&apos;t refresh the list just now. What you see may be out of date.
        </div>
      )}

      {undo && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border py-2 pl-4 pr-2 text-sm"
          style={{ ...panel, color: "#e5e7eb" }}
        >
          <span>
            <span style={mono}>{undo}</span> removed from {group.name}. Other teams tracking it keep
            their data.
          </span>
          <span className="flex gap-2">
            <button
              type="button"
              onClick={() => undoRemove(undo)}
              disabled={busy}
              className="h-10 rounded-md border px-3 text-sm text-white disabled:opacity-50"
              style={{ borderColor: "#4b5563" }}
            >
              Undo
            </button>
            <button
              type="button"
              onClick={() => setUndo(null)}
              className="h-10 rounded-md px-3 text-sm"
              style={muted}
            >
              Dismiss
            </button>
          </span>
        </div>
      )}

      <section aria-label="Summary" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi label="Tickers tracked" value={isLoading ? null : String(k.tracked)} />
        <Kpi
          label="Avg sentiment, 7 days"
          value={isLoading ? null : k.avgSentiment === null ? "—" : formatSentiment(k.avgSentiment)}
          sub={isLoading ? undefined : `${k.scored} of ${k.tracked} scored`}
        />
        <Kpi
          label="Earnings in 14 days"
          value={isLoading ? null : String(k.earningsSoon.length)}
          sub={isLoading ? undefined : k.earningsSoon.map((r) => r.ticker).join(", ") || "None"}
        />
        <Kpi label="Added this week" value={isLoading ? null : `+${k.addedThisWeek}`} />
      </section>

      <div className="flex flex-col gap-6 xl:flex-row xl:items-start">
        <section
          aria-labelledby="wl-title"
          className="min-w-0 flex-[3] rounded-lg border"
          style={panel}
        >
          <div className="flex items-center justify-between gap-3 border-b p-4" style={{ borderColor: "#374151" }}>
            <h2 id="wl-title" className="text-base font-semibold text-white">
              Tracked tickers
            </h2>
          </div>

          {canEdit && (
            <form
              className="flex flex-col gap-1.5 border-b px-4 py-3"
              style={{ borderColor: "#374151" }}
              onSubmit={(e) => {
                e.preventDefault();
                add(draft);
              }}
            >
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="add-ticker" className="text-xs" style={muted}>
                  Add to {group.name}&apos;s list
                </label>
                <input
                  id="add-ticker"
                  value={draft}
                  onChange={(e) => {
                    setDraft(e.target.value.toUpperCase());
                    setAddError("");
                  }}
                  placeholder="Symbol, e.g. AMZN"
                  autoComplete="off"
                  className="h-11 min-w-0 flex-1 rounded-md border bg-transparent px-3 text-sm uppercase text-white"
                  style={{ ...mono, borderColor: "#4b5563", background: "#111827" }}
                />
                <button
                  type="submit"
                  disabled={busy || !draft.trim()}
                  className="h-11 rounded-md px-4 text-sm font-medium text-white disabled:opacity-50"
                  style={{ background: "#2563eb" }}
                >
                  Track
                </button>
              </div>
              {addError && (
                <span role="alert" className="text-sm" style={{ color: "#fca5a5" }}>
                  {addError}
                </span>
              )}
            </form>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="text-left text-xs" style={muted}>
                  <th className="px-4 py-2 font-medium">Ticker</th>
                  <th className="px-2 py-2 text-right font-medium">Price</th>
                  <SortHeader label="1D" sortKey="change" sort={sort} onSort={setSort} />
                  <SortHeader label="Sentiment 7D" sortKey="sentiment" sort={sort} onSort={setSort} />
                  <th className="px-2 py-2 font-medium">Next earnings</th>
                  <th className="px-2 py-2 font-medium">Added by</th>
                  {canEdit && <th className="px-2 py-2"><span className="sr-only">Remove</span></th>}
                </tr>
              </thead>
              <tbody>
                {isLoading &&
                  [0, 1, 2, 3].map((i) => (
                    <tr key={i} className="border-t" style={{ borderColor: "#374151" }}>
                      <td colSpan={canEdit ? 7 : 6} className="px-4 py-3">
                        <Skeleton className="h-6 w-full" />
                      </td>
                    </tr>
                  ))}
                {!isLoading && rows.length === 0 && (
                  <tr className="border-t" style={{ borderColor: "#374151" }}>
                    <td colSpan={canEdit ? 7 : 6} className="px-4 py-6" style={muted}>
                      No tickers yet.{canEdit ? " Add the first one above." : ""}
                    </td>
                  </tr>
                )}
                {sortRows(rows, sort).map((r) => (
                  <TickerRow
                    key={r.ticker}
                    row={r}
                    selected={selected === r.ticker}
                    onSelect={() => setSelected(selected === r.ticker ? null : r.ticker)}
                    onRemove={canEdit ? () => remove(r.ticker) : undefined}
                    confirming={confirming === r.ticker}
                    onAskRemove={canEdit ? () => setConfirming(r.ticker) : undefined}
                    onCancelRemove={() => setConfirming(null)}
                    busy={busy}
                  />
                ))}
              </tbody>
            </table>
          </div>
          <p className="border-t px-4 py-3 text-xs" style={{ ...muted, borderColor: "#374151" }}>
            Select a ticker to filter the news. Prices and sentiment refresh every 15 minutes.
          </p>
        </section>

        <div className="flex min-w-0 flex-1 flex-col gap-6 xl:max-w-sm">
          <section aria-labelledby="earn-title" className="rounded-lg border" style={panel}>
            <h2 id="earn-title" className="border-b p-4 text-base font-semibold text-white" style={{ borderColor: "#374151" }}>
              Upcoming earnings
            </h2>
            {isLoading ? (
              <div className="p-4"><Skeleton className="h-16 w-full" /></div>
            ) : upcomingEarnings(rows, 60).length === 0 ? (
              <p className="p-4 text-sm" style={muted}>None in the next 60 days.</p>
            ) : (
              upcomingEarnings(rows, 60).slice(0, 5).map((r) => (
                <div key={r.ticker} className="flex items-center justify-between border-t px-4 py-3" style={{ borderColor: "#374151" }}>
                  <span className="font-medium text-white" style={mono}>{r.ticker}</span>
                  <span className="text-xs" style={{ ...mono, color: "#d1d5db" }}>
                    {formatEarningsDate(r.snapshot.next_earnings!, r.snapshot.days_to_earnings!)}
                  </span>
                </div>
              ))
            )}
          </section>

          <section aria-labelledby="news-title" className="rounded-lg border" style={panel}>
            <div className="flex min-h-11 items-center justify-between gap-2 border-b py-2 pl-4 pr-2" style={{ borderColor: "#374151" }}>
              <h2 id="news-title" className="text-base font-semibold text-white">
                {selected ? `News on ${selected}` : `Latest news on ${group.name}'s tickers`}
              </h2>
              {selected && (
                <button
                  type="button"
                  onClick={() => setSelected(null)}
                  className="h-9 rounded-md border px-3 text-xs text-white"
                  style={{ borderColor: "#4b5563" }}
                >
                  Show all
                </button>
              )}
            </div>
            {isLoading ? (
              <div className="flex flex-col gap-3 p-4">
                {[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
              </div>
            ) : newsFor(news, selected).length === 0 ? (
              <p className="p-4 text-sm" style={muted}>No articles yet.</p>
            ) : (
              newsFor(news, selected).map((a) => (
                <div key={a.id} className="flex flex-col gap-1 border-t px-4 py-3" style={{ borderColor: "#374151" }}>
                  <a href={a.url} target="_blank" rel="noopener noreferrer" className="text-sm leading-snug" style={{ color: "#93c5fd" }}>
                    {a.title}
                  </a>
                  <span className="text-xs" style={muted}>
                    <span style={mono}>{a.tickers.join(", ")}</span> · {a.source} · {formatRelativeTime(a.timestamp)} ·{" "}
                    <ArticleSentiment score={(selected ? a.sentiment_by_ticker?.[selected] : undefined) ?? a.sentiment} />
                  </span>
                </div>
              ))
            )}
          </section>
        </div>
      </div>
    </div>
  );
}

function Kpi({ label, value, sub }: { label: string; value: string | null; sub?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5 rounded-lg border p-4" style={panel}>
      <span className="text-xs" style={muted}>{label}</span>
      {value === null ? (
        <Skeleton className="h-7 w-16" />
      ) : (
        <span className="text-2xl font-medium text-white" style={mono}>{value}</span>
      )}
      {sub && <span className="truncate text-xs" style={muted}>{sub}</span>}
    </div>
  );
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string;
  sortKey: SortKey;
  sort: Sort;
  onSort: (s: Sort) => void;
}) {
  const dir = sort?.key === sortKey ? sort.dir : null;
  return (
    <th className="px-2 py-2 text-right font-medium" aria-sort={dir ? (dir === "desc" ? "descending" : "ascending") : "none"}>
      <button
        type="button"
        onClick={() => onSort(nextSort(sort, sortKey))}
        className="min-h-8 px-1"
        style={{ color: dir ? "#f9fafb" : "#9ca3af" }}
      >
        {label} {dir === "desc" ? "↓" : dir === "asc" ? "↑" : "↕"}
      </button>
    </th>
  );
}

function TickerRow({
  row,
  selected,
  onSelect,
  onRemove,
  confirming,
  onAskRemove,
  onCancelRemove,
  busy,
}: {
  row: GroupDashboardTicker;
  selected: boolean;
  onSelect: () => void;
  onRemove?: () => void;
  confirming: boolean;
  onAskRemove?: () => void;
  onCancelRemove: () => void;
  busy: boolean;
}) {
  const s = row.snapshot;
  return (
    <tr className="border-t" style={{ borderColor: "#374151", background: selected ? "#273449" : undefined }}>
      <td className="px-4 py-2">
        <button
          type="button"
          onClick={onSelect}
          aria-pressed={selected}
          className="flex min-h-11 flex-col items-start justify-center text-left"
        >
          <span className="font-medium" style={{ ...mono, color: "#93c5fd" }}>{row.ticker}</span>
          <span className="text-xs" style={muted}>{row.name}</span>
        </button>
      </td>
      <td className="px-2 py-2 text-right text-white" style={mono}>
        {s.price === null ? "—" : s.price.toFixed(2)}
      </td>
      <td className="px-2 py-2 text-right" style={{ ...mono, color: tone(s.change_pct) }}>
        {formatChange(s.change_pct)}
      </td>
      <td className="px-2 py-2 text-right" style={{ ...mono, color: tone(s.sentiment_7d) }}>
        {s.sentiment_7d === null ? "—" : formatSentiment(s.sentiment_7d)}
      </td>
      <td className="px-2 py-2" style={{ ...mono, color: "#d1d5db" }}>
        {s.next_earnings && s.days_to_earnings !== null
          ? formatEarningsDate(s.next_earnings, s.days_to_earnings)
          : "—"}
      </td>
      <td className="px-2 py-2" style={muted}>
        {row.added_by?.split("@")[0] ?? "—"}
      </td>
      {onRemove && onAskRemove && (
        <td className="px-2 py-2">
          {confirming ? (
            <span className="flex items-center justify-end gap-1">
              <button
                type="button"
                onClick={onRemove}
                disabled={busy}
                aria-label={`Confirm removing ${row.ticker} from the list`}
                className="h-11 rounded-md px-3 text-xs font-medium text-white disabled:opacity-50"
                style={{ background: "#b91c1c" }}
              >
                Remove
              </button>
              <button
                type="button"
                onClick={onCancelRemove}
                className="h-11 rounded-md px-3 text-xs"
                style={muted}
              >
                Cancel
              </button>
            </span>
          ) : (
            <button
              type="button"
              onClick={onAskRemove}
              disabled={busy}
              aria-label={`Remove ${row.ticker} from the list`}
              className="flex h-11 w-11 items-center justify-center rounded-md disabled:opacity-50"
              style={muted}
            >
              <Trash2 size={16} strokeWidth={1.5} aria-hidden="true" />
            </button>
          )}
        </td>
      )}
    </tr>
  );
}

/** The selected ticker's own score when there is one, else the article's mean. */
function ArticleSentiment({ score }: { score: number }) {
  return <span style={{ ...mono, color: sentimentColor(score) }}>{formatSentiment(score)}</span>;
}
