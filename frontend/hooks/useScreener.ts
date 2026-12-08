import { useEffect, useMemo, useState } from "react";

import type {
  MetricDefinition,
  ScreenerConfigInput,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { useGetScreenerDefinitions, useRunScreener } from "@/lib/generated/screener/screener";

const DEBOUNCE_MS = 150;

/**
 * The screen the page shows. The YAML config (from getScreenerDefinitions) is the
 * starting point; edits on the page make a draft, and every change re-runs the
 * screen on the backend (runScreener), debounced. Nothing is saved.
 */
export function useScreener() {
  const { data: defsRes, error: defsError } = useGetScreenerDefinitions();
  const defs = defsRes?.status === 200 ? defsRes.data : null;
  const [draft, setDraft] = useState<ScreenerConfigInput | null>(null);
  const config: ScreenerConfigInput | null = draft ?? defs?.config ?? null;

  const { trigger, data: runRes, isMutating, error: runError } = useRunScreener();
  useEffect(() => {
    if (!config) return;
    const timer = setTimeout(() => void trigger(config), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [config, trigger]);

  const metrics = useMemo(
    () => Object.fromEntries((defs?.metrics ?? []).map((m) => [m.key, m])) as Record<string, MetricDefinition>,
    [defs],
  );

  return {
    defaults: defs?.config ?? null,
    config,
    setConfig: setDraft,
    reset: () => setDraft(null),
    edited: draft !== null,
    metrics,
    run: runRes?.status === 200 ? runRes.data : null,
    running: isMutating,
    error: defsError ?? runError ?? (runRes && runRes.status !== 200 ? "Invalid screen settings" : null),
  };
}
