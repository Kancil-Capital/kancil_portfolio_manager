"use client";

import { useGetMe } from "@/lib/generated/me/me";
import type { Me } from "@/lib/generated/kancilPortfolioManagerAPI.schemas";

/**
 * The signed-in user's role, groups and permissions (GET /api/me), shared by
 * every component through SWR's cache. Roles change rarely and the backend
 * enforces access itself, so focus revalidation is off.
 */
export function useMe(): { me: Me | undefined; isLoading: boolean; error: unknown } {
  const { data, error, isLoading } = useGetMe({
    swr: { revalidateOnFocus: false, shouldRetryOnError: false },
  });
  return { me: data?.data, isLoading, error };
}
