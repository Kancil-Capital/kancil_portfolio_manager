"use client";

import { useState } from "react";

import { useMe } from "@/hooks/useMe";
import { hasPermission } from "@/lib/access";
import { PageSkeleton } from "@/components/access/RequirePermission";
import { AccessCheckFailed, Forbidden } from "@/components/access/Forbidden";
import { UsersTab } from "@/components/admin/UsersTab";
import { TeamsTab } from "@/components/admin/TeamsTab";
import { AuditTab } from "@/components/admin/AuditTab";

type Tab = "users" | "teams" | "audit";

/** The admin console. Each tab shows only if the user has its permission; the
 * backend and database check every change again. */
export default function AdminPage() {
  const { me, isLoading, error } = useMe();
  const [chosen, setChosen] = useState<Tab | null>(null);

  if (isLoading) return <PageSkeleton />;
  if (error || !me) return <AccessCheckFailed />;

  const tabs = ([
    ["users", "People", "users.manage"],
    ["teams", "Teams", "groups.manage"],
    ["audit", "Audit log", "audit.read"],
  ] as const).filter(([, , p]) => hasPermission(me, p));
  if (tabs.length === 0) return <Forbidden />;
  const tab = chosen && tabs.some(([id]) => id === chosen) ? chosen : tabs[0][0];

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-1">
        <span className="text-xs uppercase tracking-widest" style={{ color: "#9ca3af" }}>Admin</span>
        <h1 className="text-2xl font-semibold text-white">People, teams and audit</h1>
      </header>

      <div role="tablist" aria-label="Admin sections" className="flex gap-1 border-b" style={{ borderColor: "#374151" }}>
        {tabs.map(([id, label]) => (
          <button
            key={id}
            role="tab"
            id={`tab-${id}`}
            aria-selected={tab === id}
            aria-controls={`panel-${id}`}
            onClick={() => setChosen(id)}
            className="-mb-px h-11 border-b-2 px-4 text-sm"
            style={tab === id
              ? { borderColor: "#3b82f6", color: "#f9fafb" }
              : { borderColor: "transparent", color: "#9ca3af" }}
          >
            {label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "users" && <UsersTab myId={me.user_id} canInviteToTeam={hasPermission(me, "groups.manage")} />}
        {tab === "teams" && <TeamsTab myId={me.user_id} canListUsers={hasPermission(me, "users.manage")} />}
        {tab === "audit" && <AuditTab />}
      </div>
    </div>
  );
}
