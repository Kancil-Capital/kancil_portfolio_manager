"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { supabase } from "@/lib/supabaseClient";
import {
  linkErrorMessage,
  linkUserId,
  MIN_PASSWORD_LENGTH,
  otherAccountMessage,
  parseAuthFragment,
  passwordProblem,
} from "@/lib/authLink";
import { Skeleton } from "@/components/ui/Skeleton";

type State =
  | { step: "checking" }
  | { step: "ready"; email: string | null; invited: boolean }
  | { step: "problem"; message: string };

const input =
  "rounded border px-3 py-2.5 text-sm text-white outline-none transition-colors placeholder:text-[#4b5563] focus:border-[#3b82f6]";
const inputStyle = { background: "#111827", borderColor: "#374151" };
const label = "text-xs font-medium uppercase tracking-wider";

/**
 * Where invite emails land: new people choose their password here. Also works
 * for anyone already signed in who wants to change theirs.
 */
export default function SetPasswordPage() {
  const router = useRouter();
  const [state, setState] = useState<State>({ step: "checking" });
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const link = parseAuthFragment(window.location.hash);
      // The tokens shouldn't stay in the address bar or the browser history
      if (link.kind !== "none") {
        window.history.replaceState(null, "", window.location.pathname);
      }
      if (link.kind === "error") {
        // Shown text is fixed; what the link said goes to the console for whoever debugs it
        console.warn("Auth link error", link.code, link.description);
        if (!cancelled) setState({ step: "problem", message: link.message });
        return;
      }
      if (link.kind === "session") {
        // Never silently replace someone's session with another account's
        const { data: current } = await supabase.auth.getUser();
        if (current.user && current.user.id !== linkUserId(link.accessToken)) {
          if (!cancelled) setState({ step: "problem", message: otherAccountMessage(current.user.email ?? null) });
          return;
        }
        const { error: sessionError } = await supabase.auth.setSession({
          access_token: link.accessToken,
          refresh_token: link.refreshToken,
        });
        if (sessionError) {
          if (!cancelled) {
            setState({ step: "problem", message: linkErrorMessage(null) });
          }
          return;
        }
      }
      const { data } = await supabase.auth.getUser();
      if (cancelled) return;
      if (!data.user) {
        setState({
          step: "problem",
          message: "Open the link in your invite email to set your password. Already have one? Sign in instead.",
        });
        return;
      }
      // "Welcome" only for an invite link; any other link that signs someone in
      // (a future recovery or magic link) gets the plain "Change your password"
      setState({
        step: "ready",
        email: data.user.email ?? null,
        invited: link.kind === "session" && link.type === "invite",
      });
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const problem = passwordProblem(password, confirm);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setSaving(true);
    const { error: updateError } = await supabase.auth.updateUser({ password });
    setSaving(false);
    if (updateError) {
      setError(updateError.message || "Couldn't save your password. Try again.");
      return;
    }
    router.replace("/");
  }

  return (
    <main className="relative flex min-h-screen flex-col items-center justify-center bg-[#111827] px-4">
      <div className="bg-grid absolute inset-0 opacity-40" />
      <div className="relative z-10 w-full max-w-sm animate-fade-up">
        <div className="mb-8 text-center">
          <span className="text-lg font-medium uppercase tracking-[0.15em] text-white">Kancil Capital</span>
        </div>

        <div
          className="rounded-lg border p-6"
          style={{ background: "#1f2937", borderColor: "#374151", borderLeftWidth: "3px", borderLeftColor: "#3b82f6" }}
        >
          {state.step === "checking" && (
            <div className="flex flex-col gap-3" aria-busy="true" aria-label="Checking your link">
              <Skeleton className="h-5 w-48" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          )}

          {state.step === "problem" && (
            <div className="flex flex-col gap-4">
              <h1 className="text-base font-medium text-white">Can&apos;t set a password</h1>
              <p role="alert" className="text-sm" style={{ color: "#d1d5db" }}>{state.message}</p>
              <Link href="/login" className="flex h-10 items-center justify-center rounded text-sm font-medium text-white" style={{ background: "#3b82f6" }}>
                Go to sign in
              </Link>
            </div>
          )}

          {state.step === "ready" && (
            <>
              <h1 className="mb-1 text-base font-medium text-white">
                {state.invited ? "Welcome. Choose your password" : "Change your password"}
              </h1>
              <p className="mb-6 text-xs" style={{ color: "#9ca3af" }}>
                {state.email ? <>For <span className="text-white">{state.email}</span>. </> : null}
                At least {MIN_PASSWORD_LENGTH} characters.
              </p>
              <form onSubmit={handleSubmit} className="flex flex-col gap-4">
                {/* Lets password managers save it under the right account */}
                <input type="email" autoComplete="username" value={state.email ?? ""} readOnly hidden />
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="new-password" className={label} style={{ color: "#9ca3af" }}>New password</label>
                  <input id="new-password" type="password" autoComplete="new-password" required
                    value={password} onChange={(e) => setPassword(e.target.value)} className={input} style={inputStyle} />
                </div>
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="confirm-password" className={label} style={{ color: "#9ca3af" }}>Confirm password</label>
                  <input id="confirm-password" type="password" autoComplete="new-password" required
                    value={confirm} onChange={(e) => setConfirm(e.target.value)} className={input} style={inputStyle} />
                </div>
                {error && (
                  <p role="alert" className="rounded border border-[#7f1d1d] bg-[#1f0a0a] px-3 py-2 text-xs text-[#ef4444]">{error}</p>
                )}
                <button type="submit" disabled={saving}
                  className="mt-1 flex h-10 items-center justify-center rounded text-sm font-medium text-white transition-opacity disabled:opacity-60"
                  style={{ background: "#3b82f6" }}>
                  {saving ? "Saving…" : "Save password"}
                </button>
              </form>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
