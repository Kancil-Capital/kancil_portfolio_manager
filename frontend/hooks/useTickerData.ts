import { shouldRetry } from "@/lib/apiError";
import { useGetResearch } from "@/lib/generated/research/research";
import type { TickerDeepDive } from "@/lib/types";

export function useTickerData(ticker: string) {
  // A refusal (403 not allowed, 429 over the cap, 422 bad symbol) isn't retried:
  // asking again would only repeat the lookup behind it
  const result = useGetResearch(ticker, { swr: { shouldRetryOnError: shouldRetry } });
  return {
    ...result,
    data: (result.data as { data: TickerDeepDive } | undefined)?.data,
    mutate: result.mutate,
  };
}
