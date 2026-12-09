"use client";

import { Fragment, useState } from "react";
import Link from "next/link";
import { Eye } from "lucide-react";

import { RequirePermission } from "@/components/access/RequirePermission";
import { AccessCheckFailed, Forbidden } from "@/components/access/Forbidden";
import { Skeleton } from "@/components/ui/Skeleton";
import { isForbidden } from "@/lib/apiError";
import { groupHref } from "@/lib/access";
import { formatChange } from "@/lib/groupDashboard";
import { overviewKpis, roster, teamNames, tickersFor } from "@/lib/overview";
import { formatEarningsDate, formatRelativeTime, formatSentiment } from "@/lib/formatters";
import { useGetOverview } from "@/lib/generated/overview/overview";
import type { Overview } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

const mono = { fontFamily: "var(--font-jetbrains-mono)" };
const panel = { background: "#1f2937", borderColor: "#374151" };
const muted = { color: "#9ca3af" };
const line = { borderColor: "#374151" };
const tone = (v: number | null) =>
  v === null ? "#9ca3af" : v > 0 ? "#34d399" : v < 0 ? "#f87171" : "#d1d5db";

export default function OverviewPage() {
  return (
    <RequirePermission permission="dashboard.firm">
      <FundOverview />
    </RequirePermission>
  );
}

function FundOverview() {
  const { data, error, isLoading } = useGetOverview({ swr: { revalidateOnFocus: false } });
  if (error) return isForbidden(error) ? <Forbidden /> : <AccessCheckFailed />;
  const overview = data?.status === 200 ? data.data : undefined;

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-1">
        <span className="text-xs uppercase tracking-widest" style={muted}>Fund</span>
        <h1 className="text-2xl font-semibold text-white">Fund overview</h1>
      </header>
      {isLoading || !overview ? <OverviewSkeleton /> : <OverviewBody overview={overview} />}
    </div>
  );
}

function OverviewBody({ overview }: { overview: Overview }) {
  const [open, setOpen] = useState<string | null>(null);
  const [teamFilter, setTeamFilter] = useState<string | null>(null);
  const k = overviewKpis(overview);
  const tickers = tickersFor(overview.tickers, teamFilter);

  return (
    <>
      <section aria-label="Summary" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi label="Teams" value={String(k.teams)} sub={`${k.analysts} analysts, ${k.leads} Lead Analysts`} />
        <Kpi label="Unique tickers tracked" value={String(k.uniqueTickers)} sub={`${k.pairs} team-ticker pairs`} />
        <Kpi label="Added this week" value={`+${k.addedThisWeek}`} sub="Across every team" />
        <Kpi
          label="Earnings in 14 days"
          value={String(k.earningsSoon.length)}
          sub={k.earningsSoon.map((t) => t.ticker).join(", ") || "None"}
        />
      </section>

      <section aria-labelledby="teams-title" className="rounded-lg border" style={panel}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b p-4" style={line}>
          <h2 id="teams-title" className="text-base font-semibold text-white">Team progress</h2>
          <span className="text-xs" style={muted}>Select a team to see its analysts</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead>
              <tr className="text-left text-xs" style={muted}>
                <th className="px-4 py-2 font-medium">Team</th>
                <th className="px-2 py-2 font-medium">Lead Analyst</th>
                <th className="px-2 py-2 text-right font-medium">Analysts</th>
                <th className="px-2 py-2 text-right font-medium">Tracked</th>
                <th className="px-2 py-2 text-right font-medium">Added this week</th>
                <th className="px-2 py-2 font-medium">Last added</th>
                <th className="px-4 py-2"><span className="sr-only">View as</span></th>
              </tr>
            </thead>
            <tbody>
              {overview.teams.length === 0 && (
                <tr className="border-t" style={line}>
                  <td colSpan={7} className="px-4 py-6" style={muted}>No teams yet. Create them in Admin.</td>
                </tr>
              )}
              {overview.teams.map((team) => {
                const { leads, analysts } = roster(team);
                const isOpen = open === team.id;
                return (
                  <Fragment key={team.id}>
                    <tr className="border-t" style={{ ...line, background: isOpen ? "#273449" : undefined }}>
                      <td className="px-4 py-2">
                        <button
                          type="button"
                          onClick={() => setOpen(isOpen ? null : team.id)}
                          aria-expanded={isOpen}
                          className="min-h-11 font-semibold text-white"
                        >
                          {isOpen ? "▾" : "▸"} {team.name}
                        </button>
                      </td>
                      <td className="px-2 py-2" style={{ color: "#d1d5db" }}>{leads.join(", ") || "—"}</td>
                      <td className="px-2 py-2 text-right text-white" style={mono}>{analysts.length}</td>
                      <td className="px-2 py-2 text-right text-white" style={mono}>{team.tracked}</td>
                      <td className="px-2 py-2 text-right" style={{ ...mono, color: team.added_this_week ? "#34d399" : "#9ca3af" }}>
                        {team.added_this_week ? `+${team.added_this_week}` : "0"}
                      </td>
                      <td className="px-2 py-2" style={muted}>
                        {team.last_activity ? formatRelativeTime(team.last_activity) : "—"}
                      </td>
                      <td className="px-4 py-2 text-right">
                        <Link
                          href={groupHref(team)}
                          className="inline-flex h-10 items-center gap-2 rounded-md border px-3 text-xs text-white"
                          style={{ borderColor: "#4b5563" }}
                          aria-label={`View ${team.name} read-only`}
                        >
                          <Eye size={14} aria-hidden="true" /> View as
                        </Link>
                      </td>
                    </tr>
                    {isOpen && (
                      <tr style={{ background: "#273449" }}>
                        <td colSpan={7} className="px-8 pb-4">
                          {team.members.length === 0 ? (
                            <span className="text-sm" style={muted}>No members yet.</span>
                          ) : (
                            <ul className="flex flex-wrap gap-2">
                              {team.members.map((m) => (
                                <li key={m.user_id} className="rounded-md border px-2.5 py-1.5 text-xs" style={{ ...line, background: "#111827", color: "#d1d5db" }}>
                                  {m.email ?? "—"} · {m.role === "pm" ? "Lead Analyst" : "Analyst"}
                                </li>
                              ))}
                            </ul>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="tick-title" className="rounded-lg border" style={panel}>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4" style={line}>
          <div className="flex flex-col gap-1">
            <h2 id="tick-title" className="text-base font-semibold text-white">Tracked tickers across teams</h2>
            <span className="text-xs" style={muted}>One data pull per symbol, however many teams track it</span>
          </div>
          <div className="flex flex-wrap gap-1" role="group" aria-label="Filter by team">
            {[{ slug: null, name: "All" }, ...overview.teams].map((t) => {
              const on = teamFilter === t.slug;
              return (
                <button
                  key={t.slug ?? "all"}
                  type="button"
                  aria-pressed={on}
                  onClick={() => setTeamFilter(t.slug)}
                  className="h-9 min-w-11 rounded-md border px-3 text-xs"
                  style={on ? { borderColor: "#3b82f6", background: "#1e3a8a", color: "#f9fafb" } : { ...line, color: "#d1d5db" }}
                >
                  {t.name}
                </button>
              );
            })}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="text-left text-xs" style={muted}>
                <th className="px-4 py-2 font-medium">Ticker</th>
                <th className="px-2 py-2 font-medium">Tracked by</th>
                <th className="px-2 py-2 text-right font-medium">1D</th>
                <th className="px-2 py-2 text-right font-medium">Sentiment 7D</th>
                <th className="px-4 py-2 font-medium">Next earnings</th>
              </tr>
            </thead>
            <tbody>
              {tickers.length === 0 && (
                <tr className="border-t" style={line}>
                  <td colSpan={5} className="px-4 py-6" style={muted}>No tickers tracked yet.</td>
                </tr>
              )}
              {tickers.map((t) => (
                <tr key={t.ticker} className="border-t" style={line}>
                  <td className="px-4 py-3">
                    <Link href={`/research/${encodeURIComponent(t.ticker)}`} className="font-medium" style={{ ...mono, color: "#93c5fd" }}>
                      {t.ticker}
                    </Link>
                    <span className="ml-2 text-xs" style={muted}>{t.name}</span>
                  </td>
                  <td className="px-2 py-3" style={{ color: "#d1d5db" }}>{teamNames(overview, t.teams)}</td>
                  <td className="px-2 py-3 text-right" style={{ ...mono, color: tone(t.snapshot.change_pct) }}>
                    {formatChange(t.snapshot.change_pct)}
                  </td>
                  <td className="px-2 py-3 text-right" style={{ ...mono, color: tone(t.snapshot.sentiment_7d) }}>
                    {t.snapshot.sentiment_7d === null ? "—" : formatSentiment(t.snapshot.sentiment_7d)}
                  </td>
                  <td className="px-4 py-3" style={{ ...mono, color: "#d1d5db" }}>
                    {t.snapshot.next_earnings && t.snapshot.days_to_earnings !== null
                      ? formatEarningsDate(t.snapshot.next_earnings, t.snapshot.days_to_earnings)
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function Kpi({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5 rounded-lg border p-4" style={panel}>
      <span className="text-xs" style={muted}>{label}</span>
      <span className="text-2xl font-medium text-white" style={mono}>{value}</span>
      <span className="truncate text-xs" style={muted}>{sub}</span>
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div className="flex flex-col gap-6" aria-busy="true" aria-label="Loading">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24 w-full" />)}
      </div>
      <Skeleton className="h-56 w-full" />
      <Skeleton className="h-72 w-full" />
    </div>
  );
}
