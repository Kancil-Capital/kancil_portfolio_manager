/** Pure helpers for the admin console (/admin). UX only: the database refuses
 * anything these would hide (self-edits, admin changes, non-empty deletes). */

import { ApiError } from "@/lib/apiError";
import type {
  AdminGroup,
  AdminUser,
  AuditEntry,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

export const ROLE_LABEL: Record<AdminUser["role"], string> = {
  admin: "Admin",
  member: "Analyst",
  readonly: "Viewer",
};

export const GROUP_ROLE_LABEL = { pm: "Lead Analyst", analyst: "Analyst" } as const;

/** Older audit pages, with the id of the first page's last entry they continue from. */
export type OlderAudit = { boundary: number | null; entries: AuditEntry[]; done: boolean };

/** The older entries that still follow `firstPage`. If the first page was refetched
 * and now ends somewhere else (new entries pushed the boundary), what was loaded
 * no longer joins up with it, so it's dropped and "Load older" starts again. */
export function olderFor(loaded: OlderAudit, firstPage: AuditEntry[]): OlderAudit {
  const boundary = firstPage.length ? firstPage[firstPage.length - 1].id : null;
  return loaded.boundary === boundary ? loaded : { boundary, entries: [], done: false };
}

/** admin is only ever changed from a direct database session. */
export function isProtected(user: Pick<AdminUser, "role">): boolean {
  return user.role === "admin";
}

/** Can this console user change `user`'s role or disable them? */
export function canEditAccount(user: AdminUser, myId: string | undefined): boolean {
  return user.user_id !== myId && !isProtected(user);
}

/** People who could be added to `group`: not in it yet, not disabled, not me. */
export function addableUsers(users: AdminUser[], group: AdminGroup, myId: string | undefined) {
  const inGroup = new Set(group.members.map((m) => m.user_id));
  return users.filter((u) => !inGroup.has(u.user_id) && !u.disabled && u.user_id !== myId);
}

/** A team's short name (its URL), from its display name: "Alpha Fund" → "alpha-fund". */
export function slugify(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "") // drop accents: "Été" → "Ete"
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/, "");
}

const str = (v: unknown) => (typeof v === "string" ? v : undefined);
const roleName = (v: unknown) =>
  (str(v) && (ROLE_LABEL as Record<string, string>)[str(v)!]) ||
  (str(v) && (GROUP_ROLE_LABEL as Record<string, string>)[str(v)!]) ||
  str(v) ||
  "?";

/** One line saying what happened, e.g. "Set viewer@ from Viewer to Analyst". */
export function describeAudit(e: AuditEntry): string {
  const who = e.target_email ?? "an account";
  const team = e.group_name ?? str(e.after?.name) ?? str(e.before?.name) ?? "a team";
  switch (e.action) {
    case "users.invite":
      return `Invited ${str(e.after?.email) ?? who} as ${roleName(e.after?.role)}`;
    case "users.disable":
      return `Disabled ${who}`;
    case "users.enable":
      return `Re-enabled ${who}`;
    case "user_roles.insert":
      return `Created ${who} as ${roleName(e.after?.role)}`;
    case "user_roles.update":
      return `Set ${who} from ${roleName(e.before?.role)} to ${roleName(e.after?.role)}`;
    case "user_roles.delete":
      return `Removed ${who}'s role`;
    case "group_members.insert":
      return `Added ${who} to ${team} as ${roleName(e.after?.role)}`;
    case "group_members.update":
      return `Made ${who} ${roleName(e.after?.role)} of ${team}`;
    case "group_members.delete":
      return `Removed ${who} from ${team}`;
    case "groups.insert":
      return `Created team ${team}`;
    case "groups.update":
      return `Renamed team ${str(e.before?.name) ?? "?"} to ${str(e.after?.name) ?? "?"}`;
    case "groups.delete":
      return `Deleted team ${team}`;
    default:
      return e.action;
  }
}

/** Who did it: the app user, or the database user for a direct change. */
export function auditActor(e: AuditEntry): string {
  return e.actor_email ?? (e.db_user ? `${e.db_user} (database)` : "—");
}

/** The detail from an API refusal, or a generic message. */
export function adminErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    try {
      const detail = JSON.parse(error.body)?.detail;
      if (typeof detail === "string") return detail;
    } catch {
      /* not JSON */
    }
    if (error.status === 403) return "You're not allowed to do that.";
  }
  return "That didn't work. Try again in a moment.";
}
