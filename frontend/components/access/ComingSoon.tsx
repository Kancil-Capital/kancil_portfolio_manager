/** Placeholder body for a page whose content lands in a later PR. */
export function ComingSoon({ title, detail }: { title: string; detail: string }) {
  return (
    <div
      className="flex flex-col items-start gap-3 rounded-lg border border-dashed px-8 py-12"
      style={{ background: "#1f2937", borderColor: "#4b5563" }}
    >
      <span className="text-xs uppercase tracking-widest" style={{ color: "#9ca3af" }}>
        Coming soon
      </span>
      <h1 className="text-xl font-semibold text-white">{title}</h1>
      <p className="max-w-lg text-sm" style={{ color: "#d1d5db" }}>
        {detail}
      </p>
    </div>
  );
}
