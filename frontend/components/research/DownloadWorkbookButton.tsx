"use client";

import { useState } from "react";
import { Download } from "lucide-react";

import { getAuthHeader } from "@/lib/fetcher";
import { getDownloadValuationWorkbookUrl } from "@/lib/generated/valuation/valuation";

export function DownloadWorkbookButton({ ticker }: { ticker: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function download() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(getDownloadValuationWorkbookUrl(ticker), {
        headers: await getAuthHeader(),
      });
      if (!res.ok) throw new Error(`Download failed (${res.status})`);
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `${ticker} valuation.xlsx`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Download failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <button
        onClick={download}
        disabled={busy}
        className="flex items-center gap-1.5 rounded border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
        style={{ background: "#111827", borderColor: "#374151", color: "#F9FAFB" }}
      >
        <Download size={12} />
        {busy ? "Preparing…" : "Valuation workbook"}
      </button>
      {error && (
        <span className="text-[10px]" style={{ color: "#EF4444" }}>
          {error}
        </span>
      )}
    </div>
  );
}
