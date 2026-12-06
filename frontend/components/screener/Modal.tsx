import { useEffect, useState } from "react";
import { Copy, X } from "lucide-react";

import type { ScreenerConfigInput } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { toYaml } from "@/lib/screenerConfig";

export function Modal({ title, subtitle, wide, onClose, children }: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  wide?: boolean;
  onClose: () => void;
  children: React.ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/55" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
        className={`max-h-[86vh] overflow-auto rounded-2xl border border-[#3a4658] bg-[#1f2937] ${wide ? "w-[min(820px,94vw)]" : "w-[min(620px,94vw)]"}`}
      >
        <div className="flex items-start gap-3 border-b border-[#2b3646] px-5 py-4">
          <div className="min-w-0 flex-1">
            <div className="text-base font-semibold text-[#f9fafb]">{title}</div>
            {subtitle && <div className="text-xs text-[#9ca3af]">{subtitle}</div>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="text-[#9ca3af] hover:text-[#f9fafb]">
            <X size={16} />
          </button>
        </div>
        <div className="px-5 py-4">{children}</div>
      </div>
    </div>
  );
}

export function ConfigModal({ config, onClose }: { config: ScreenerConfigInput; onClose: () => void }) {
  const yaml = toYaml(config);
  const [copied, setCopied] = useState(false);
  return (
    <Modal wide onClose={onClose} title="Screen as config"
      subtitle={<>What the backend loads from <span className="font-mono">backend/config/screener_config.yaml</span></>}>
      <p className="mb-2.5 text-xs text-[#9ca3af]">
        Edits on this page are not saved. To make them the cycle&apos;s defaults, copy this into
        the config file; the backend reloads it without a restart.
      </p>
      <pre className="max-h-[55vh] overflow-auto rounded-lg border border-[#2b3646] bg-[#111827] p-3 font-mono text-[11.5px] leading-relaxed text-[#e5e7eb]">
        {yaml}
      </pre>
      <div className="mt-2.5 flex justify-end">
        <button type="button"
          onClick={() => navigator.clipboard.writeText(yaml).then(() => setCopied(true))}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#3b82f6] bg-[#3b82f6] px-2.5 py-1.5 text-[12.5px] font-medium text-white hover:brightness-110">
          <Copy size={13} /> {copied ? "Copied" : "Copy YAML"}
        </button>
      </div>
    </Modal>
  );
}
