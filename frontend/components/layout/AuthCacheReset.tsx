"use client";

import { useEffect } from "react";
import { mutate } from "swr";
import { cacheResetFor } from "@/lib/authCache";
import { supabase } from "@/lib/supabaseClient";

/**
 * Drops SWR's cache whenever the signed-in user changes without a page reload,
 * so no page or nav runs on the previous user's data (see lib/authCache.ts).
 * Lives in the root layout so it keeps listening across /login.
 */
export function AuthCacheReset() {
  useEffect(() => {
    let current: string | null | undefined;
    const { data } = supabase.auth.onAuthStateChange((_event, session) => {
      const next = session?.user.id ?? null;
      const { clear, revalidate } = cacheResetFor(current, next);
      current = next;
      if (clear) mutate(() => true, undefined, { revalidate });
    });
    return () => data.subscription.unsubscribe();
  }, []);
  return null;
}
