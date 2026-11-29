import { describe, expect, test } from "bun:test";

import {
  groupHref,
  hasGroupPermission,
  hasPermission,
  isActive,
  landingPath,
  navFor,
  roleLabel,
} from "@/lib/access";
import { ApiError, isForbidden } from "@/lib/apiError";
import type { Me } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

// The seeded users, as GET /api/me returns them (see backend tests/helpers.py)
const ALPHA = "a1a1a1a1-0000-0000-0000-000000000001";
const BETA = "b2b2b2b2-0000-0000-0000-000000000002";
const GROUP = ["group.read", "group.watchlist.edit"];
const ADMIN = ["audit.read", "groups.manage", "research.read", "tickers.create",
  "tickers.manage_any", "users.invite", "users.manage"];

const me = (role: Me["role"], permissions: string[], groups: Me["groups"] = []): Me => ({
  user_id: "00000000-0000-0000-0000-000000000000",
  email: `${role}@kancil.test`,
  role,
  permissions,
  groups,
});
const alpha = (role: "pm" | "analyst") => ({ id: ALPHA, slug: "alpha", name: "Alpha", role, permissions: GROUP });

const seeded = {
  admin: me("admin", ADMIN),
  cio: me("cio", [...ADMIN, "dashboard.firm", "groups.read_all"]),
  pm: me("member", ["research.read", "tickers.create"], [alpha("pm")]),
  analyst: me("member", ["research.read", "tickers.create"], [alpha("analyst")]),
  analyst2: me("member", ["research.read", "tickers.create"],
    [{ id: BETA, slug: "beta", name: "Beta", role: "analyst", permissions: GROUP }]),
  viewer: me("readonly", ["research.read"]),
};

const navHrefs = (m: Me) => navFor(m).map((s) => [s.title, s.items.map((i) => i.href)]);
const RESEARCH = ["/research", "/calendar", "/news", "/tickers"];

describe("landingPath", () => {
  test.each([
    ["admin", "/admin"],
    ["cio", "/overview"],
    ["pm", "/groups/alpha"],
    ["analyst", "/groups/alpha"],
    ["analyst2", "/groups/beta"],
    ["viewer", "/research"],
  ] as const)("%s lands on %s", (name, path) => {
    expect(landingPath(seeded[name])).toBe(path);
  });

  test("a member with no group lands on research", () => {
    expect(landingPath(me("member", ["research.read"]))).toBe("/research");
  });
});

describe("navFor", () => {
  test("cio: overview and admin, then research", () => {
    expect(navHrefs(seeded.cio)).toEqual([["Fund", ["/overview", "/admin"]], ["Research", RESEARCH]]);
  });

  test("admin: admin but no firm overview", () => {
    expect(navHrefs(seeded.admin)).toEqual([["Fund", ["/admin"]], ["Research", RESEARCH]]);
  });

  test("pm and analyst get the same nav", () => {
    expect(navHrefs(seeded.pm)).toEqual([["My team", ["/groups/alpha"]], ["Research", RESEARCH]]);
    expect(navHrefs(seeded.analyst)).toEqual(navHrefs(seeded.pm));
  });

  test("several groups are listed under My teams", () => {
    const both = me("member", ["research.read"], [alpha("analyst"), seeded.analyst2.groups[0]]);
    expect(navHrefs(both)[0]).toEqual(["My teams", ["/groups/alpha", "/groups/beta"]]);
  });

  test("viewer: research only", () => {
    expect(navHrefs(seeded.viewer)).toEqual([["Research", RESEARCH]]);
  });

  test("nothing before /api/me has loaded", () => {
    expect(navFor(undefined)).toEqual([]);
  });
});

describe("roleLabel", () => {
  test.each([
    ["admin", "Admin"],
    ["cio", "CIO"],
    ["pm", "Lead Analyst"],
    ["analyst", "Analyst"],
    ["viewer", "Viewer"],
  ] as const)("%s → %s", (name, label) => {
    expect(roleLabel(seeded[name])).toBe(label);
  });

  test("a member with no group is a Member", () => {
    expect(roleLabel(me("member", ["research.read"]))).toBe("Member");
  });
});

describe("permissions", () => {
  test("hasPermission", () => {
    expect(hasPermission(seeded.cio, "dashboard.firm")).toBe(true);
    expect(hasPermission(seeded.admin, "dashboard.firm")).toBe(false);
    expect(hasPermission(undefined, "research.read")).toBe(false);
  });

  test("members have their group's permissions only", () => {
    expect(hasGroupPermission(seeded.analyst, ALPHA, "group.watchlist.edit")).toBe(true);
    expect(hasGroupPermission(seeded.analyst, BETA, "group.read")).toBe(false);
    expect(hasGroupPermission(seeded.analyst2, ALPHA, "group.read")).toBe(false);
  });

  test("groups.read_all reads every group but edits none (View-as)", () => {
    expect(hasGroupPermission(seeded.cio, ALPHA, "group.read")).toBe(true);
    expect(hasGroupPermission(seeded.cio, BETA, "group.read")).toBe(true);
    expect(hasGroupPermission(seeded.cio, ALPHA, "group.watchlist.edit")).toBe(false);
  });

  test("admin and viewer can't read a group", () => {
    expect(hasGroupPermission(seeded.admin, ALPHA, "group.read")).toBe(false);
    expect(hasGroupPermission(seeded.viewer, ALPHA, "group.read")).toBe(false);
    expect(hasGroupPermission(undefined, ALPHA, "group.read")).toBe(false);
  });
});

describe("helpers", () => {
  test("groupHref encodes the slug", () => {
    expect(groupHref({ slug: "alpha" })).toBe("/groups/alpha");
    expect(groupHref({ slug: "a/b?c" })).toBe("/groups/a%2Fb%3Fc");
  });

  test("isActive matches the page and pages under it, not prefixes", () => {
    expect(isActive("/research", "/research")).toBe(true);
    expect(isActive("/research/NVDA", "/research")).toBe(true);
    expect(isActive("/researchers", "/research")).toBe(false);
  });

  test("ApiError keeps the status; isForbidden spots a 403", () => {
    const e = new ApiError(403, '{"detail":"Missing permission: users.manage"}');
    expect(e.message).toBe('API 403: {"detail":"Missing permission: users.manage"}');
    expect(isForbidden(e)).toBe(true);
    expect(isForbidden(new ApiError(401, ""))).toBe(false);
    expect(isForbidden(new Error("API 403: x"))).toBe(false);
  });
});
