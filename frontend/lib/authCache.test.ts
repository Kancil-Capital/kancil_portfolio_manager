import { describe, expect, test } from "bun:test";
import { cacheResetFor } from "./authCache";

describe("cacheResetFor", () => {
  test("the page's first auth event only records the user", () => {
    expect(cacheResetFor(undefined, "a")).toEqual({ clear: false, revalidate: false });
    expect(cacheResetFor(undefined, null)).toEqual({ clear: false, revalidate: false });
  });

  test("the same user (token refresh, session restore) keeps the cache", () => {
    expect(cacheResetFor("a", "a")).toEqual({ clear: false, revalidate: false });
    expect(cacheResetFor(null, null)).toEqual({ clear: false, revalidate: false });
  });

  test("signing out clears the cache without refetching", () => {
    expect(cacheResetFor("a", null)).toEqual({ clear: true, revalidate: false });
  });

  test("a different user clears the cache and refetches as them", () => {
    expect(cacheResetFor("a", "b")).toEqual({ clear: true, revalidate: true });
    expect(cacheResetFor(null, "b")).toEqual({ clear: true, revalidate: true });
  });
});
