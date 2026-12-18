/**
 * What the signed-in user sees: nav, landing page and role badge, worked out
 * from GET /api/me. UX only. The backend checks every request itself, so
 * hiding a link here never grants or removes access.
 *
 * Decisions use permissions, not role names, so they follow the permission
 * matrix in the database (see the authz migration).
 */

import type { Me, MeGroup } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

export type NavItem = { label: string; href: string };
export type NavSection = { title: string; items: NavItem[] };

export function hasPermission(me: Me | undefined, permission: string): boolean {
  return !!me && me.permissions.includes(permission);
}

/** Mirrors the backend: a member's group permissions, plus group.read on any
 * group for groups.read_all (an admin's read-only View-as). */
export function hasGroupPermission(
  me: Me | undefined,
  groupId: string,
  permission: string,
): boolean {
  if (!me) return false;
  const group = me.groups.find((g) => g.id === groupId);
  if (group?.permissions.includes(permission)) return true;
  return permission === "group.read" && hasPermission(me, "groups.read_all");
}

export function groupHref(group: Pick<MeGroup, "slug">): string {
  return `/groups/${encodeURIComponent(group.slug)}`;
}

/** Where "/" sends you: the firm overview, then admin, then your first
 * group, then research. */
export function landingPath(me: Me): string {
  if (hasPermission(me, "dashboard.firm")) return "/overview";
  if (hasPermission(me, "users.manage") || hasPermission(me, "groups.manage")) return "/admin";
  if (me.groups.length > 0) return groupHref(me.groups[0]);
  return "/research";
}

const RESEARCH: NavItem[] = [
  { label: "Research", href: "/research" },
  { label: "Screener", href: "/screener" },
  { label: "Calendar", href: "/calendar" },
  { label: "News", href: "/news" },
  { label: "Sentiment Portal", href: "/sentiment-portal" },
  { label: "Tickers", href: "/tickers" },
];

export function navFor(me: Me | undefined): NavSection[] {
  if (!me) return [];
  const sections: NavSection[] = [];

  const fund: NavItem[] = [];
  if (hasPermission(me, "dashboard.firm")) fund.push({ label: "Overview", href: "/overview" });
  if (hasPermission(me, "users.manage") || hasPermission(me, "groups.manage")) {
    fund.push({ label: "Admin", href: "/admin" });
  }
  if (fund.length) sections.push({ title: "Fund", items: fund });

  if (me.groups.length) {
    sections.push({
      title: me.groups.length === 1 ? "My team" : "My teams",
      items: me.groups.map((g) => ({ label: g.name, href: groupHref(g) })),
    });
  }

  if (hasPermission(me, "research.read")) sections.push({ title: "Research", items: RESEARCH });
  return sections;
}

/** The badge under the user's email. PM and analyst have the same rights; the
 * Lead Analyst title is only for the record. */
export function roleLabel(me: Me): string {
  switch (me.role) {
    case "admin":
      return "Admin";
    case "readonly":
      return "Viewer";
    case "member":
      if (me.groups.some((g) => g.role === "pm")) return "Lead Analyst";
      return me.groups.length ? "Analyst" : "Member";
  }
}

/** Is `href` the current page (or a page under it)? */
export function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}
