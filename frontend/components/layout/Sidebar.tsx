"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import {
  BarChart2, Calendar, Newspaper, List, CircleUser, Filter, LayoutDashboard, LogOut, Shield,
  TextSearch, Users,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useMe } from "@/hooks/useMe";
import { isActive, navFor, roleLabel } from "@/lib/access";
import { Skeleton } from "@/components/ui/Skeleton";
import { signOutThisBrowser } from "@/lib/signOut";
import { supabase } from "@/lib/supabaseClient";

const icons: Record<string, LucideIcon> = {
  "/overview": LayoutDashboard,
  "/admin": Shield,
  "/research": BarChart2,
  "/screener": Filter,
  "/calendar": Calendar,
  "/news": Newspaper,
  "/sentiment-portal": TextSearch,
  "/tickers": List,
};

export function Sidebar() {
  const pathname = usePathname();
  const { me, isLoading } = useMe();
  const sections = navFor(me);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutFailed, setSignOutFailed] = useState(false);

  async function handleSignOut() {
    setSigningOut(true);
    setSignOutFailed(false);
    if (!(await signOutThisBrowser(supabase))) {
      // Still signed in: say so rather than showing the login page
      setSigningOut(false);
      setSignOutFailed(true);
      return;
    }
    // Full page load, not router.replace: it also clears the in-memory SWR cache,
    // so the next person on a shared computer doesn't see this user's data.
    window.location.replace("/login");
  }

  return (
    <aside
      className="fixed left-0 top-0 flex h-screen w-60 flex-col border-r"
      style={{ background: "#1f2937", borderColor: "#374151" }}
    >
      {/* Wordmark */}
      <div className="flex items-center gap-3 border-b px-4 py-5" style={{ borderColor: "#374151" }}>
        <div
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded"
          style={{ background: "#1e3a8a" }}
        >
          <span
            className="text-xs font-semibold tracking-widest text-white"
            style={{ fontFamily: "var(--font-jetbrains-mono)" }}
          >
            KC
          </span>
        </div>
        <div className="flex flex-col">
          <span className="text-sm font-medium tracking-wide text-white">
            Kancil Capital
          </span>
          <span className="text-[10px] uppercase tracking-widest" style={{ color: "#6b7280" }}>
            Research Terminal
          </span>
        </div>
      </div>

      {/* Nav */}
      <nav aria-label="Main" className="flex flex-col gap-0.5 overflow-y-auto px-2 pt-4">
        {isLoading && (
          <div className="flex flex-col gap-2 px-2" aria-busy="true" aria-label="Loading navigation">
            {[0, 1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-7 w-full" />
            ))}
          </div>
        )}
        {sections.map((section, i) => (
          <div key={section.title} className={i ? "mt-4" : ""}>
            <p
              className="mb-1 px-2 text-[10px] font-medium uppercase tracking-widest"
              style={{ color: "#6b7280" }}
            >
              {section.title}
            </p>
            {section.items.map(({ label, href }) => {
              const active = isActive(pathname, href);
              const Icon = icons[href] ?? Users;
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className="flex items-center gap-3 rounded px-2 py-2 text-sm transition-colors"
                  style={{
                    color: active ? "#f9fafb" : "#9ca3af",
                    background: active ? "#374151" : "transparent",
                    borderLeft: active ? "2px solid #3b82f6" : "2px solid transparent",
                  }}
                >
                  <Icon size={15} strokeWidth={active ? 2 : 1.5} aria-hidden="true" />
                  {label}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Spacer */}
      <div className="flex-1" />

      {/* User */}
      <div className="border-t px-4 py-4" style={{ borderColor: "#374151" }}>
        <div className="flex items-center gap-3">
          <div
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full"
            style={{ background: "#374151" }}
          >
            <CircleUser size={16} style={{ color: "#9ca3af" }} />
          </div>
          <div className="min-w-0 flex-1">
            {me ? (
              <>
                <p className="truncate text-xs font-medium text-white">{me.email ?? "—"}</p>
                <span
                  className="inline-block rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider"
                  style={{ background: "#1e3a8a", color: "#93c5fd" }}
                >
                  {roleLabel(me)}
                </span>
              </>
            ) : (
              <div className="flex flex-col gap-1.5">
                <Skeleton className="h-3 w-32" />
                <Skeleton className="h-3 w-14" />
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={handleSignOut}
            disabled={signingOut}
            aria-label="Sign out"
            title="Sign out"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded transition-colors hover:bg-[#374151] disabled:opacity-50"
            style={{ color: "#9ca3af" }}
          >
            <LogOut size={15} strokeWidth={1.5} />
          </button>
        </div>
        {signOutFailed && (
          <p role="alert" className="mt-2 text-[11px]" style={{ color: "var(--color-negative)" }}>
            Couldn&apos;t sign out. Check your connection and try again.
          </p>
        )}
      </div>
    </aside>
  );
}
