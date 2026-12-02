/**
 * Sign out of this browser only. The default scope ("global") would also end
 * the person's sessions on their other devices, e.g. signing out on a
 * university PC would log them out on their laptop and phone too.
 *
 * Returns false if Supabase couldn't sign out: the session is then still valid,
 * so the caller must not send the person to /login as if they were signed out.
 */
type AuthClient = {
  auth: { signOut: (options: { scope: "local" }) => Promise<{ error: unknown }> };
};

export async function signOutThisBrowser(client: AuthClient): Promise<boolean> {
  const { error } = await client.auth.signOut({ scope: "local" });
  return !error;
}
