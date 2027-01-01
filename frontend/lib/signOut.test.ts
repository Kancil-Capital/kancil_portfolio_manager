import { describe, expect, test } from "bun:test";
import { signOutThisBrowser } from "./signOut";

function fakeClient(error: unknown) {
  const calls: unknown[] = [];
  return {
    calls,
    auth: {
      signOut: async (options: { scope: "local" }) => {
        calls.push(options);
        return { error };
      },
    },
  };
}

describe("signOutThisBrowser", () => {
  test("signs out this browser only, not the person's other devices", async () => {
    const client = fakeClient(null);
    expect(await signOutThisBrowser(client)).toBe(true);
    expect(client.calls).toEqual([{ scope: "local" }]);
  });

  test("reports a failed sign-out, so the caller doesn't pretend it worked", async () => {
    expect(await signOutThisBrowser(fakeClient(new Error("network")))).toBe(false);
  });
});
