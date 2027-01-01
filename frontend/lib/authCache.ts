/**
 * When the signed-in user changes without a page reload (signed out in another
 * tab, or a different person logs in after the session expired), SWR's
 * in-memory cache still holds the previous user's data, /api/me included, so
 * the landing page and nav would follow the wrong user. AuthCacheReset uses
 * this to decide when to drop that cache.
 *
 * `previous` is undefined until the first auth event of the page; that one
 * only records who's signed in.
 */
export type CacheReset = { clear: boolean; revalidate: boolean };

export function cacheResetFor(previous: string | null | undefined, next: string | null): CacheReset {
  if (previous === undefined || previous === next) return { clear: false, revalidate: false };
  // Refetch only if someone is signed in: requests would 401 otherwise
  return { clear: true, revalidate: next !== null };
}
