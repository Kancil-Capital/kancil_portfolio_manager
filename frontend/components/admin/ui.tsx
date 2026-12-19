/** Small shared pieces for the admin console tabs. */

export const mono = { fontFamily: "var(--font-jetbrains-mono)" };
export const panel = { background: "#1f2937", borderColor: "#374151" };
export const muted = { color: "#9ca3af" };
export const line = { borderColor: "#374151" };
export const field = "h-11 rounded-md border px-3 text-sm text-white";
export const fieldStyle = { borderColor: "#4b5563", background: "#111827" };
export const primary = "h-11 rounded-md px-4 text-sm font-medium text-white disabled:opacity-50";
export const secondary = "h-10 rounded-md border px-3 text-xs text-white disabled:opacity-50";

export function Pill({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "blue" | "amber" | "red" }) {
  const colors = {
    neutral: { background: "#374151", color: "#e5e7eb" },
    blue: { background: "#1e3a8a", color: "#bfdbfe" },
    amber: { background: "#78350f", color: "#fde68a" },
    red: { background: "#7f1d1d", color: "#fecaca" },
  }[tone];
  return (
    <span className="inline-block rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider" style={colors}>
      {children}
    </span>
  );
}

export function Notice({ message, kind }: { message: string; kind: "error" | "ok" }) {
  return (
    <p
      role={kind === "error" ? "alert" : "status"}
      className="rounded-md border px-4 py-2 text-sm"
      style={kind === "error"
        ? { background: "#450a0a", borderColor: "#b91c1c", color: "#fecaca" }
        : { background: "#064e3b", borderColor: "#10b981", color: "#d1fae5" }}
    >
      {message}
    </p>
  );
}
