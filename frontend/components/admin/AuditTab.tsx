"use client";

import { useState } from "react";

import { listAuditLog, useListAuditLog } from "@/lib/generated/admin/admin";
import { adminErrorMessage, auditActor, describeAudit, olderFor, type OlderAudit } from "@/lib/admin";
import { formatRelativeTime } from "@/lib/formatters";
import { Skeleton } from "@/components/ui/Skeleton";
import { line, mono, muted, Notice, panel, secondary } from "@/components/admin/ui";

const PAGE = 50;

/** The access-control audit log: newest first, append-only. */
export function AuditTab() {
  const first = useListAuditLog({ limit: PAGE }, { swr: { revalidateOnFocus: false } });
  const [loaded, setLoaded] = useState<OlderAudit>({ boundary: null, entries: [], done: false });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const firstPage = first.data?.status === 200 ? first.data.data : [];
  // Older pages only count while they still join up with the first page
  const older = olderFor(loaded, firstPage);
  const entries = [...firstPage, ...older.entries];
  const exhausted = older.done || (!first.isLoading && firstPage.length < PAGE);

  async function loadOlder() {
    const last = entries[entries.length - 1];
    if (!last) return;
    setBusy(true);
    setError("");
    try {
      const r = await listAuditLog({ limit: PAGE, before: last.id });
      const page = r.status === 200 ? r.data : [];
      setLoaded({ ...older, entries: [...older.entries, ...page], done: page.length < PAGE });
    } catch (e) {
      setError(adminErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="audit-title" className="rounded-lg border" style={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b p-4" style={line}>
        <h2 id="audit-title" className="text-base font-semibold text-white">Audit log</h2>
        <span className="text-xs" style={muted}>Every role, team and account change. Entries can&apos;t be edited or deleted.</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[680px] text-sm">
          <thead>
            <tr className="text-left text-xs" style={muted}>
              <th className="px-4 py-2 font-medium">When</th>
              <th className="px-2 py-2 font-medium">Who</th>
              <th className="px-4 py-2 font-medium">What</th>
            </tr>
          </thead>
          <tbody>
            {first.isLoading &&
              [0, 1, 2, 3, 4].map((i) => (
                <tr key={i} className="border-t" style={line}>
                  <td colSpan={3} className="px-4 py-3"><Skeleton className="h-5 w-full" /></td>
                </tr>
              ))}
            {!first.isLoading && entries.length === 0 && (
              <tr className="border-t" style={line}><td colSpan={3} className="px-4 py-6" style={muted}>Nothing logged yet.</td></tr>
            )}
            {entries.map((e) => (
              <tr key={e.id} className="border-t" style={line}>
                <td className="whitespace-nowrap px-4 py-2" style={{ ...mono, color: "#d1d5db" }} title={e.at}>
                  {formatRelativeTime(e.at)}
                </td>
                <td className="px-2 py-2" style={{ color: "#d1d5db" }}>{auditActor(e)}</td>
                <td className="px-4 py-2 text-white">{describeAudit(e)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error && <div className="p-4"><Notice message={error} kind="error" /></div>}
      {!exhausted && entries.length > 0 && (
        <div className="border-t p-4" style={line}>
          <button type="button" onClick={loadOlder} disabled={busy} className={secondary} style={{ borderColor: "#4b5563" }}>
            Load older entries
          </button>
        </div>
      )}
    </section>
  );
}
