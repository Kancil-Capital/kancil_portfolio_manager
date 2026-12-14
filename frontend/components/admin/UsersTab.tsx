"use client";

import { useState } from "react";

import {
  disableUser,
  enableUser,
  inviteUser,
  setUserRole,
  useListAdminGroups,
  useListUsers,
} from "@/lib/generated/admin/admin";
import type { AdminUser } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { adminErrorMessage, canEditAccount, GROUP_ROLE_LABEL, ROLE_LABEL } from "@/lib/admin";
import { formatRelativeTime } from "@/lib/formatters";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  field, fieldStyle, line, muted, Notice, panel, Pill, primary, secondary,
} from "@/components/admin/ui";

export function UsersTab({ myId, canInviteToTeam }: { myId: string; canInviteToTeam: boolean }) {
  const users = useListUsers({ swr: { revalidateOnFocus: false } });
  const groups = useListAdminGroups({ swr: { revalidateOnFocus: false, enabled: canInviteToTeam } });
  const [notice, setNotice] = useState<{ message: string; kind: "error" | "ok" } | null>(null);
  const [busy, setBusy] = useState(false);

  const list = users.data?.status === 200 ? users.data.data : [];
  const teams = groups.data?.status === 200 ? groups.data.data : [];

  /** Runs a change and reports whether it worked, so a form only clears its
   * input (or closes) on success and keeps what the admin typed otherwise. */
  async function run(action: () => Promise<unknown>, ok: string): Promise<boolean> {
    setBusy(true);
    setNotice(null);
    try {
      await action();
      setNotice({ message: ok, kind: "ok" });
      await Promise.all([users.mutate(), canInviteToTeam ? groups.mutate() : null]);
      return true;
    } catch (e) {
      setNotice({ message: adminErrorMessage(e), kind: "error" });
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <InviteForm
        busy={busy}
        teams={teams.map((t) => ({ id: t.id, name: t.name }))}
        canInviteToTeam={canInviteToTeam}
        onInvite={(email, role, groupId) =>
          run(
            () => inviteUser({ email, role, group_id: groupId || null }),
            `Invite sent to ${email}. They'll get an email to set up their account.`,
          )
        }
      />
      {notice && <Notice {...notice} />}

      <section aria-labelledby="users-title" className="rounded-lg border" style={panel}>
        <h2 id="users-title" className="border-b p-4 text-base font-semibold text-white" style={line}>
          Accounts
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead>
              <tr className="text-left text-xs" style={muted}>
                <th className="px-4 py-2 font-medium">Email</th>
                <th className="px-2 py-2 font-medium">Role</th>
                <th className="px-2 py-2 font-medium">Teams</th>
                <th className="px-2 py-2 font-medium">Last sign-in</th>
                <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {users.isLoading &&
                [0, 1, 2, 3].map((i) => (
                  <tr key={i} className="border-t" style={line}>
                    <td colSpan={5} className="px-4 py-3"><Skeleton className="h-6 w-full" /></td>
                  </tr>
                ))}
              {list.map((u) => (
                <UserRow
                  key={u.user_id}
                  user={u}
                  editable={canEditAccount(u, myId)}
                  isMe={u.user_id === myId}
                  busy={busy}
                  onRole={(role) => run(() => setUserRole(u.user_id, { role }), `${u.email} is now ${ROLE_LABEL[role]}.`)}
                  onToggle={() =>
                    run(
                      () => (u.disabled ? enableUser(u.user_id) : disableUser(u.user_id)),
                      u.disabled ? `${u.email} can sign in again.` : `${u.email} is disabled and signed out of the app.`,
                    )
                  }
                />
              ))}
            </tbody>
          </table>
        </div>
        <p className="border-t px-4 py-3 text-xs" style={{ ...muted, ...line }}>
          Admin accounts are only changed from a direct database session, and nobody can change their own role.
        </p>
      </section>
    </div>
  );
}

function InviteForm({
  busy, teams, canInviteToTeam, onInvite,
}: {
  busy: boolean;
  teams: { id: string; name: string }[];
  canInviteToTeam: boolean;
  onInvite: (email: string, role: "member" | "readonly", groupId: string) => Promise<boolean>;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"member" | "readonly">("member");
  const [groupId, setGroupId] = useState("");

  return (
    <form
      aria-labelledby="invite-title"
      className="flex flex-col gap-3 rounded-lg border p-4"
      style={panel}
      onSubmit={async (e) => {
        e.preventDefault();
        if (!(await onInvite(email.trim(), role, role === "member" ? groupId : ""))) return;
        setEmail("");
        setGroupId("");
      }}
    >
      <h2 id="invite-title" className="text-base font-semibold text-white">Invite someone</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-[240px] flex-1 flex-col gap-1 text-xs" style={muted}>
          Email
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
            placeholder="name@student.manchester.ac.uk" className={field} style={fieldStyle} />
        </label>
        <label className="flex flex-col gap-1 text-xs" style={muted}>
          Role
          <select value={role} onChange={(e) => setRole(e.target.value as "member" | "readonly")}
            className={field} style={fieldStyle}>
            <option value="member">Analyst</option>
            <option value="readonly">Viewer (read-only)</option>
          </select>
        </label>
        {canInviteToTeam && role === "member" && (
          <label className="flex flex-col gap-1 text-xs" style={muted}>
            Team
            <select value={groupId} onChange={(e) => setGroupId(e.target.value)} className={field} style={fieldStyle}>
              <option value="">No team yet</option>
              {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
        )}
        <button type="submit" disabled={busy || !email.trim()} className={primary} style={{ background: "#2563eb" }}>
          Send invite
        </button>
      </div>
      <p className="text-xs" style={muted}>
        New people join as Analysts unless you pick Viewer. Choose a team to add them to it as an analyst.
      </p>
    </form>
  );
}

function UserRow({
  user, editable, isMe, busy, onRole, onToggle,
}: {
  user: AdminUser;
  editable: boolean;
  isMe: boolean;
  busy: boolean;
  onRole: (role: "member" | "readonly") => void;
  onToggle: () => void;
}) {
  return (
    <tr className="border-t" style={{ ...line, opacity: user.disabled ? 0.6 : 1 }}>
      <td className="px-4 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-white">{user.email ?? "—"}</span>
          {isMe && <Pill tone="blue">You</Pill>}
          {user.invited && <Pill tone="amber">Invited</Pill>}
          {user.disabled && <Pill tone="red">Disabled</Pill>}
        </div>
      </td>
      <td className="px-2 py-2">
        {editable ? (
          <select
            aria-label={`Role for ${user.email}`}
            value={user.role}
            disabled={busy}
            onChange={(e) => onRole(e.target.value as "member" | "readonly")}
            className="h-10 rounded-md border px-2 text-sm text-white"
            style={fieldStyle}
          >
            <option value="member">Analyst</option>
            <option value="readonly">Viewer</option>
          </select>
        ) : (
          <span style={{ color: "#d1d5db" }}>{ROLE_LABEL[user.role]}</span>
        )}
      </td>
      <td className="px-2 py-2" style={{ color: "#d1d5db" }}>
        {user.groups.length
          ? user.groups.map((g) => `${g.name} (${GROUP_ROLE_LABEL[g.role]})`).join(", ")
          : <span style={muted}>—</span>}
      </td>
      <td className="px-2 py-2" style={muted}>
        {user.last_sign_in_at ? formatRelativeTime(user.last_sign_in_at) : "Never"}
      </td>
      <td className="px-4 py-2 text-right">
        {editable && (
          <button type="button" onClick={onToggle} disabled={busy} className={secondary} style={{ borderColor: "#4b5563" }}>
            {user.disabled ? "Enable" : "Disable"}
          </button>
        )}
      </td>
    </tr>
  );
}
