"use client";

import { useState } from "react";

import {
  createGroup,
  deleteGroup,
  removeGroupMember,
  renameGroup,
  setGroupMember,
  useListAdminGroups,
  useListUsers,
} from "@/lib/generated/admin/admin";
import type { AdminGroup, AdminUser } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { addableUsers, adminErrorMessage, GROUP_ROLE_LABEL, slugify } from "@/lib/admin";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  field, fieldStyle, line, mono, muted, Notice, panel, primary, secondary,
} from "@/components/admin/ui";

type GroupRole = "pm" | "analyst";

export function TeamsTab({ myId, canListUsers }: { myId: string; canListUsers: boolean }) {
  const groups = useListAdminGroups({ swr: { revalidateOnFocus: false } });
  const users = useListUsers({ swr: { revalidateOnFocus: false, enabled: canListUsers } });
  const [notice, setNotice] = useState<{ message: string; kind: "error" | "ok" } | null>(null);
  const [busy, setBusy] = useState(false);

  const teams = groups.data?.status === 200 ? groups.data.data : [];
  const people = users.data?.status === 200 ? users.data.data : [];

  /** Runs a change and reports whether it worked, so a form only clears its
   * input (or closes) on success and keeps what the admin typed otherwise. */
  async function run(action: () => Promise<unknown>, ok: string): Promise<boolean> {
    setBusy(true);
    setNotice(null);
    try {
      await action();
      setNotice({ message: ok, kind: "ok" });
      await Promise.all([groups.mutate(), canListUsers ? users.mutate() : null]);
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
      <CreateTeamForm busy={busy} onCreate={(name, slug) => run(() => createGroup({ name, slug }), `Team ${name} created.`)} />
      {notice && <Notice {...notice} />}
      {groups.isLoading && [0, 1].map((i) => <Skeleton key={i} className="h-40 w-full" />)}
      {!groups.isLoading && teams.length === 0 && (
        <p className="text-sm" style={muted}>No teams yet.</p>
      )}
      {teams.map((team) => (
        <TeamCard
          key={team.id}
          team={team}
          candidates={addableUsers(people, team, myId)}
          busy={busy}
          run={run}
        />
      ))}
      <p className="text-xs" style={muted}>
        Members can be added or removed at any time. Lead Analyst and Analyst have the same access; the title is for the
        record. You can&apos;t add yourself to a team.
      </p>
    </div>
  );
}

function CreateTeamForm({ busy, onCreate }: { busy: boolean; onCreate: (name: string, slug: string) => Promise<boolean> }) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugEdited, setSlugEdited] = useState(false);
  const shown = slugEdited ? slug : slugify(name);

  return (
    <form
      aria-labelledby="create-team-title"
      className="flex flex-col gap-3 rounded-lg border p-4"
      style={panel}
      onSubmit={async (e) => {
        e.preventDefault();
        if (!(await onCreate(name.trim(), shown))) return;   // keep what was typed
        setName("");
        setSlug("");
        setSlugEdited(false);
      }}
    >
      <h2 id="create-team-title" className="text-base font-semibold text-white">Create a team</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-xs" style={muted}>
          Name
          <input required maxLength={80} value={name} onChange={(e) => setName(e.target.value)}
            placeholder="Gamma" className={field} style={fieldStyle} />
        </label>
        <label className="flex min-w-[160px] flex-col gap-1 text-xs" style={muted}>
          Short name (in the URL)
          <input required pattern="[a-z0-9][a-z0-9\-]{0,39}" value={shown}
            onChange={(e) => { setSlug(e.target.value.toLowerCase()); setSlugEdited(true); }}
            className={field} style={{ ...fieldStyle, ...mono }} />
        </label>
        <button type="submit" disabled={busy || !name.trim() || !shown} className={primary} style={{ background: "#2563eb" }}>
          Create team
        </button>
      </div>
    </form>
  );
}

function TeamCard({
  team, candidates, busy, run,
}: {
  team: AdminGroup;
  candidates: AdminUser[];
  busy: boolean;
  run: (action: () => Promise<unknown>, ok: string) => Promise<boolean>;
}) {
  const [renaming, setRenaming] = useState(false);
  const [newName, setNewName] = useState(team.name);
  const [addId, setAddId] = useState("");
  const [addRole, setAddRole] = useState<GroupRole>("analyst");
  const empty = team.members.length === 0;

  return (
    <section aria-label={`Team ${team.name}`} className="rounded-lg border" style={panel}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4" style={line}>
        {renaming ? (
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={async (e) => {
              e.preventDefault();
              if (await run(() => renameGroup(team.id, { name: newName.trim() }), `Renamed to ${newName.trim()}.`)) {
                setRenaming(false);
              }
            }}
          >
            <label className="sr-only" htmlFor={`rename-${team.id}`}>New name for {team.name}</label>
            <input id={`rename-${team.id}`} required maxLength={80} value={newName}
              onChange={(e) => setNewName(e.target.value)} className={field} style={fieldStyle} />
            <button type="submit" disabled={busy || !newName.trim()} className={secondary} style={{ borderColor: "#4b5563" }}>Save</button>
            <button type="button" onClick={() => { setRenaming(false); setNewName(team.name); }} className={secondary} style={{ borderColor: "#4b5563" }}>Cancel</button>
          </form>
        ) : (
          <h3 className="text-base font-semibold text-white">
            {team.name} <span className="ml-1 text-xs font-normal" style={{ ...muted, ...mono }}>/{team.slug}</span>
          </h3>
        )}
        <div className="flex gap-2">
          {!renaming && (
            <button type="button" onClick={() => setRenaming(true)} className={secondary} style={{ borderColor: "#4b5563" }}>
              Rename
            </button>
          )}
          <button
            type="button"
            disabled={busy || !empty}
            title={empty ? undefined : "Remove its members and tickers first"}
            onClick={() => {
              if (window.confirm(`Delete team ${team.name}? This can't be undone.`)) {
                run(() => deleteGroup(team.id), `Team ${team.name} deleted.`);
              }
            }}
            className={secondary}
            style={{ borderColor: "#7f1d1d", color: "#fecaca" }}
          >
            Delete
          </button>
        </div>
      </div>

      <ul>
        {team.members.length === 0 && <li className="px-4 py-3 text-sm" style={muted}>No members yet.</li>}
        {team.members.map((m) => (
          <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-2 first:border-t-0" style={line}>
            <span className="text-sm text-white">{m.email ?? "—"}</span>
            <div className="flex items-center gap-2">
              <select
                aria-label={`Role of ${m.email} in ${team.name}`}
                value={m.role}
                disabled={busy}
                onChange={(e) => {
                  const role = e.target.value as GroupRole;
                  run(() => setGroupMember(team.id, m.user_id, { role }), `${m.email} is now ${GROUP_ROLE_LABEL[role]} of ${team.name}.`);
                }}
                className="h-10 rounded-md border px-2 text-sm text-white"
                style={fieldStyle}
              >
                <option value="pm">Lead Analyst</option>
                <option value="analyst">Analyst</option>
              </select>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => removeGroupMember(team.id, m.user_id), `${m.email} removed from ${team.name}.`)}
                className={secondary}
                style={{ borderColor: "#4b5563" }}
                aria-label={`Remove ${m.email} from ${team.name}`}
              >
                Remove
              </button>
            </div>
          </li>
        ))}
      </ul>

      <form
        className="flex flex-wrap items-end gap-2 border-t p-4"
        style={line}
        onSubmit={async (e) => {
          e.preventDefault();
          const person = candidates.find((c) => c.user_id === addId);
          if (await run(() => setGroupMember(team.id, addId, { role: addRole }),
            `${person?.email ?? "Member"} added to ${team.name}.`)) {
            setAddId("");
          }
        }}
      >
        <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-xs" style={muted}>
          Add a member
          <select value={addId} onChange={(e) => setAddId(e.target.value)} className={field} style={fieldStyle}>
            <option value="">Choose someone…</option>
            {candidates.map((c) => <option key={c.user_id} value={c.user_id}>{c.email}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs" style={muted}>
          As
          <select value={addRole} onChange={(e) => setAddRole(e.target.value as GroupRole)} className={field} style={fieldStyle}>
            <option value="analyst">Analyst</option>
            <option value="pm">Lead Analyst</option>
          </select>
        </label>
        <button type="submit" disabled={busy || !addId} className={primary} style={{ background: "#2563eb" }}>Add</button>
      </form>
    </section>
  );
}
