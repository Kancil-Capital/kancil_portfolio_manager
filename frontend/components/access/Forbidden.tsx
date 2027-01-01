import Link from "next/link";
import { ShieldAlert } from "lucide-react";

/** Shown instead of a page the user may not open. Never a blank screen. */
export function Forbidden({
  title = "You don't have access to this page",
  detail = "Your role doesn't include it. If you think it should, ask the CTO or CIO.",
}: {
  title?: string;
  detail?: string;
}) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-lg border px-8 py-12"
      style={{ background: "#1f2937", borderColor: "#374151" }}
    >
      <ShieldAlert size={20} style={{ color: "#f59e0b" }} aria-hidden="true" />
      <span className="text-xs uppercase tracking-widest" style={{ color: "#9ca3af" }}>
        403 · Forbidden
      </span>
      <h1 className="text-xl font-semibold text-white">{title}</h1>
      <p className="max-w-lg text-sm" style={{ color: "#d1d5db" }}>
        {detail}
      </p>
      <Link
        href="/"
        className="mt-2 rounded px-4 py-2 text-sm font-medium text-white"
        style={{ background: "#2563eb" }}
      >
        Go to my home page
      </Link>
    </div>
  );
}

/** When /api/me itself fails: say so rather than guessing what to show. */
export function AccessCheckFailed() {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-lg border px-8 py-12"
      style={{ background: "#1f2937", borderColor: "#374151" }}
    >
      <span className="text-xs uppercase tracking-widest" style={{ color: "#9ca3af" }}>
        Couldn&apos;t check your access
      </span>
      <h1 className="text-xl font-semibold text-white">Something went wrong loading your account</h1>
      <p className="max-w-lg text-sm" style={{ color: "#d1d5db" }}>
        The server didn&apos;t answer. Reload the page; if it keeps happening, tell the tech lead.
      </p>
    </div>
  );
}
