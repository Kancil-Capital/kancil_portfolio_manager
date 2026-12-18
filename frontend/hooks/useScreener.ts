import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type {
  MetricDefinition,
  ScreenerConfigInput,
  ScreenerRun,
} from "@/lib/generated/kancilPortfolioManagerAPI.schemas";
import { useGetScreenerDefinitions, useRunScreener } from "@/lib/generated/screener/screener";
import { runErrorMessage } from "@/lib/screener";

const DEBOUNCE_MS = 150;

/**
 * The screen the page shows. The YAML config (from getScreenerDefinitions) is the
 * starting point; edits on the page make a draft, and every change re-runs the
 * screen on the backend (runScreener), debounced, with at most one request in
 * flight: while one runs, only the latest settings wait to be sent. Nothing is saved.
 * A run the backend rejects keeps the last good results on screen and reports
 * `runError`, so the page can say what's wrong next to the edit rather than go blank.
 */
export function useScreener() {
  const { data: defsRes, error: defsError } = useGetScreenerDefinitions();
  const defs = defsRes?.status === 200 ? defsRes.data : null;
  const [draft, setDraft] = useState<ScreenerConfigInput | null>(null);
  const config: ScreenerConfigInput | null = draft ?? defs?.config ?? null;

  const { trigger, isMutating } = useRunScreener();
  const [run, setRun] = useState<ScreenerRun | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const pending = useRef<ScreenerConfigInput | null>(null);
  const busy = useRef(false);
  const send = useCallback(async () => {
    if (busy.current || !pending.current) return;
    busy.current = true;
    const next = pending.current;
    pending.current = null;
    try {
      const res = await trigger(next);
      if (res.status === 200) {
        setRun(res.data);
        setRunError(null);
      }
    } catch (e) {
      setRunError(runErrorMessage(e));
    } finally {
      busy.current = false;
      if (pending.current) void send();
    }
  }, [trigger]);
  useEffect(() => {
    if (!config) return;
    const timer = setTimeout(() => {
      pending.current = config;
      void send();
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [config, send]);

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
    run,
    running: isMutating,
    runError, // the latest edit was rejected; `run` still holds the last good results
    // Nothing to show at all: the definitions failed, or the first run did
    error: defsError ?? (!run && runError ? runError : null),
  };
}
