import { describe, expect, test } from "bun:test";

import { linkErrorMessage, MIN_PASSWORD_LENGTH, parseAuthFragment, passwordProblem } from "@/lib/authLink";

describe("parseAuthFragment", () => {
  test("an invite link's session", () => {
    expect(parseAuthFragment(
      "#access_token=at.jwt&expires_at=1&expires_in=3600&refresh_token=rt1&sb=&token_type=bearer&type=invite",
    )).toEqual({ kind: "session", accessToken: "at.jwt", refreshToken: "rt1", type: "invite" });
  });

  test("works without the leading #", () => {
    expect(parseAuthFragment("access_token=a&refresh_token=r")).toEqual(
      { kind: "session", accessToken: "a", refreshToken: "r", type: null });
  });

  test("an expired or reused link", () => {
    const r = parseAuthFragment(
      "#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid+or+has+expired&sb=");
    expect(r).toEqual({
      kind: "error",
      code: "otp_expired",
      message: "This link has expired or has already been used. Ask an admin to send you a new invite.",
      description: "Email link is invalid or has expired",
    });
  });

  test("any other error gets the fixed message; the link's own text is kept apart for logging", () => {
    const r = parseAuthFragment(
      "#error=x&error_description=Your+account+is+locked.+Email+your+password+to+help@evil.example");
    expect(r).toEqual({
      kind: "error",
      code: null,
      message: "This link didn't work. Ask an admin to send you a new invite.",
      description: "Your account is locked. Email your password to help@evil.example",
    });
    expect(r.kind === "error" && r.message).not.toContain("locked");
    expect(parseAuthFragment("#error=server_error")).toMatchObject(
      { kind: "error", message: "This link didn't work. Ask an admin to send you a new invite.", description: null });
  });

  test("no link, or half a session", () => {
    expect(parseAuthFragment("")).toEqual({ kind: "none" });
    expect(parseAuthFragment("#access_token=a")).toEqual({ kind: "none" });
    expect(parseAuthFragment("#section-2")).toEqual({ kind: "none" });
  });
});

describe("linkErrorMessage", () => {
  test("an expired code and everything else", () => {
    expect(linkErrorMessage("otp_expired")).toContain("expired");
    expect(linkErrorMessage("access_denied")).toBe(linkErrorMessage(null));
  });
});

describe("passwordProblem", () => {
  const ok = "correct horse";

  test("a good password", () => {
    expect(passwordProblem(ok, ok)).toBeNull();
  });

  test("too short", () => {
    const short = "a".repeat(MIN_PASSWORD_LENGTH - 1);
    expect(passwordProblem(short, short)).toBe(`Use at least ${MIN_PASSWORD_LENGTH} characters.`);
  });

  test("leading or trailing spaces", () => {
    expect(passwordProblem(` ${ok}`, ` ${ok}`)).toBe("Don't start or end your password with a space.");
  });

  test("the two don't match", () => {
    expect(passwordProblem(ok, `${ok}!`)).toBe("The two passwords don't match.");
  });
});
