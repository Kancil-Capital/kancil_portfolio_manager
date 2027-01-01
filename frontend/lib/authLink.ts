/**
 * The link in an invite email lands on /set-password with the session in the
 * URL fragment (#access_token=…&refresh_token=…&type=invite), or an error
 * (#error=…&error_code=otp_expired&error_description=…).
 *
 * Supabase sends invites this way (implicit flow) because the admin API can't
 * use PKCE, and our browser client is PKCE-only, so it won't pick the session
 * up itself. The page reads it with parseAuthFragment and calls setSession.
 */

export type AuthLink =
  | { kind: "session"; accessToken: string; refreshToken: string; type: string | null }
  | { kind: "error"; code: string | null; message: string; description: string | null }
  | { kind: "none" };

export const MIN_PASSWORD_LENGTH = 8;

const EXPIRED = "This link has expired or has already been used. Ask an admin to send you a new invite.";
const FAILED = "This link didn't work. Ask an admin to send you a new invite.";

/** What to tell the person for an error code. Fixed texts only: the link's own
 * `error_description` is whatever the sender of the link wrote, so it is never
 * shown (the page logs it instead). */
export function linkErrorMessage(code: string | null): string {
  return code === "otp_expired" ? EXPIRED : FAILED;
}

export function parseAuthFragment(hash: string): AuthLink {
  const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
  if (params.get("error") || params.get("error_code")) {
    const code = params.get("error_code");
    return {
      kind: "error",
      code,
      message: linkErrorMessage(code),
      description: params.get("error_description"),
    };
  }
  const accessToken = params.get("access_token");
  const refreshToken = params.get("refresh_token");
  if (accessToken && refreshToken) {
    const type = params.get("type");
    // Only the links Supabase emails for this page. Anything else could be a
    // link someone crafted to sign the visitor into their own account.
    if (!type || !LINK_TYPES.has(type)) {
      return { kind: "error", code: null, message: FAILED, description: `Unexpected link type: ${type}` };
    }
    return { kind: "session", accessToken, refreshToken, type };
  }
  return { kind: "none" };
}

const LINK_TYPES = new Set(["invite", "recovery"]);

/** The user id (`sub`) in a link's access token, unverified: only used to see
 * whether the link is for whoever is signed in already. */
export function linkUserId(accessToken: string): string | null {
  try {
    const payload = accessToken.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const sub = JSON.parse(atob(payload)).sub;
    return typeof sub === "string" ? sub : null;
  } catch {
    return null;
  }
}

/** Shown instead of switching accounts when the link is for someone else. */
export function otherAccountMessage(email: string | null): string {
  return `You're signed in as ${email ?? "another account"}. Sign out, then open the link in your email again.`;
}

/** Why this password can't be used, or null if it's fine. */
export function passwordProblem(password: string, confirm: string): string | null {
  if (password.length < MIN_PASSWORD_LENGTH) {
    return `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  }
  if (password.trim() !== password) return "Don't start or end your password with a space.";
  if (password !== confirm) return "The two passwords don't match.";
  return null;
}
