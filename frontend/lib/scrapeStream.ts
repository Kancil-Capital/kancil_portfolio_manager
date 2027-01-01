/**
 * Helpers for the scrape-stream WebSocket (see hooks/useScrapeStream.ts).
 *
 * The WebSocket bypasses the Next.js /api proxy, so it goes straight to
 * NEXT_PUBLIC_API_BASE_URL (http → ws, https → wss). The access token is sent
 * in the first message, never in the URL: URLs end up in access logs.
 */

export function scrapeStreamUrl(apiBase: string, ticker: string): string {
  const base = apiBase.replace(/\/+$/, "").replace(/^http/, "ws");
  return `${base}/api/research/${encodeURIComponent(ticker)}/scrape-stream`;
}

export function authMessage(token: string): string {
  return JSON.stringify({ type: "auth", token });
}
