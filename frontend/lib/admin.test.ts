import { describe, expect, test } from "bun:test";

import {
  addableUsers,
  adminErrorMessage,
  auditActor,
  canEditAccount,
  describeAudit,
  isProtected,
  olderFor,
  slugify,
} from "@/lib/admin";
import { ApiError } from "@/lib/apiError";
import type { AdminGroup, AdminUser, AuditEntry } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

const user = (id: string, role: AdminUser["role"], extra: Partial<AdminUser> = {}): AdminUser => ({
  user_id: id, email: `${id}@kancil.test`, role, disabled: false, invited: false,
  created_at: null, last_sign_in_at: null, groups: [], ...extra,
});
const USERS = [user("admin", "admin"), user("pm", "member"),
  user("analyst", "member"), user("viewer", "readonly"), user("gone", "member", { disabled: true })];
const ALPHA: AdminGroup = { id: "a", slug: "alpha", name: "Alpha", members: [
  { user_id: "pm", email: "pm@kancil.test", role: "pm" },
  { user_id: "analyst", email: "analyst@kancil.test", role: "analyst" },
] };

const entry = (action: string, extra: Partial<AuditEntry> = {}): AuditEntry => ({
  id: 1, at: "2026-11-29T10:00:00Z", action, actor_email: "admin@kancil.test", db_user: "authenticator",
  target_email: "viewer@kancil.test", group_name: null, before: null, after: null, ...extra,
});

describe("who can be edited", () => {
  test("admin is protected", () => {
    expect(USERS.filter(isProtected).map((u) => u.user_id)).toEqual(["admin"]);
  });

  test("nobody edits themselves or an admin account", () => {
    expect(USERS.filter((u) => canEditAccount(u, "admin")).map((u) => u.user_id)).toEqual(
      ["pm", "analyst", "viewer", "gone"]);
    expect(canEditAccount(USERS[2], "analyst")).toBe(false);
  });

  test("addable users: not in the team, not disabled, not me", () => {
    expect(addableUsers(USERS, ALPHA, "viewer").map((u) => u.user_id)).toEqual(["admin"]);
  });
});

describe("olderFor", () => {
  const e = (id: number) => entry("x", { id });
  const page = [e(30), e(29), e(28)];

  test("older entries stay while the first page still ends where they continue from", () => {
    const loaded = { boundary: 28, entries: [e(27), e(26)], done: true };
    expect(olderFor(loaded, page)).toBe(loaded);
  });

  test("a refetched first page with a different end drops them, so nothing is skipped", () => {
    const loaded = { boundary: 28, entries: [e(27), e(26)], done: true };
    // two new entries arrived, so the page now ends at 30 and 27..26 aren't adjacent to it
    expect(olderFor(loaded, [e(32), e(31), e(30)])).toEqual({ boundary: 30, entries: [], done: false });
  });

  test("an empty first page starts from nothing", () => {
    expect(olderFor({ boundary: 5, entries: [e(4)], done: false }, [])).toEqual(
      { boundary: null, entries: [], done: false });
  });
});

describe("slugify", () => {
  test.each([
    ["Alpha", "alpha"],
    ["Alpha Fund II", "alpha-fund-ii"],
    ["  Beta & Gamma! ", "beta-gamma"],
    ["Équipe Été", "equipe-ete"],
    ["---", ""],
    ["a".repeat(50), "a".repeat(40)],
  ])("%p → %p", (name, slug) => {
    expect(slugify(name)).toBe(slug);
  });

  test("never ends in a dash after cutting to 40", () => {
    expect(slugify(`${"a".repeat(39)} b`)).toBe("a".repeat(39));
  });
});

describe("describeAudit", () => {
  test.each([
    [entry("users.invite", { target_email: "new@kancil.test", after: { email: "new@kancil.test", role: "member" } }),
      "Invited new@kancil.test as Analyst"],
    [entry("users.disable"), "Disabled viewer@kancil.test"],
    [entry("users.enable"), "Re-enabled viewer@kancil.test"],
    [entry("user_roles.insert", { after: { role: "readonly" } }), "Created viewer@kancil.test as Viewer"],
    [entry("user_roles.update", { before: { role: "readonly" }, after: { role: "member" } }),
      "Set viewer@kancil.test from Viewer to Analyst"],
    [entry("group_members.insert", { group_name: "Alpha", after: { role: "analyst" } }),
      "Added viewer@kancil.test to Alpha as Analyst"],
    [entry("group_members.update", { group_name: "Alpha", after: { role: "pm" } }),
      "Made viewer@kancil.test Lead Analyst of Alpha"],
    [entry("group_members.delete", { group_name: "Alpha" }), "Removed viewer@kancil.test from Alpha"],
    [entry("groups.insert", { target_email: null, after: { name: "Gamma" } }), "Created team Gamma"],
    [entry("groups.update", { before: { name: "Gamma" }, after: { name: "Gamma Fund" } }),
      "Renamed team Gamma to Gamma Fund"],
    [entry("groups.delete", { group_name: "Gamma" }), "Deleted team Gamma"],
    [entry("something.new"), "something.new"],
  ])("%#", (e, text) => {
    expect(describeAudit(e)).toBe(text);
  });

  test("auditActor falls back to the database user", () => {
    expect(auditActor(entry("x"))).toBe("admin@kancil.test");
    expect(auditActor(entry("x", { actor_email: null, db_user: "postgres" }))).toBe("postgres (database)");
    expect(auditActor(entry("x", { actor_email: null, db_user: null }))).toBe("—");
  });
});

describe("adminErrorMessage", () => {
  test("uses the API's detail", () => {
    expect(adminErrorMessage(new ApiError(403, '{"detail":"You cannot change your own role"}')))
      .toBe("You cannot change your own role");
  });

  test("falls back when there's no detail", () => {
    expect(adminErrorMessage(new ApiError(403, "<html>"))).toBe("You're not allowed to do that.");
    expect(adminErrorMessage(new ApiError(500, ""))).toBe("That didn't work. Try again in a moment.");
    expect(adminErrorMessage(new TypeError("Failed to fetch"))).toBe("That didn't work. Try again in a moment.");
  });
});
