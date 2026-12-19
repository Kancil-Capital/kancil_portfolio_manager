/** A non-2xx API response. `status` lets pages tell 401/403 from other errors. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly body: string,
  ) {
    super(`API ${status}: ${body}`);
    this.name = "ApiError";
  }
}

export function isForbidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403;
}

/** The API's `detail` text from an error body, if it has one. */
export function errorDetail(error: ApiError): string | null {
  try {
    const detail = (JSON.parse(error.body) as { detail?: unknown }).detail;
    return typeof detail === "string" ? detail : null;
  } catch {
    return null;
  }
}

/** Should SWR try the request again? Not for most 4xx: the server understood
 * and refused (not allowed, over the daily cap, not a symbol), and asking again
 * only repeats the work behind it. A 401 is retried: the login token may have
 * expired just before a refresh, and the next try sends the new one. */
export function shouldRetry(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  return error.status === 401 || error.status < 400 || error.status >= 500;
}

/** What to tell someone whose research page for `ticker` failed to load. */
export function researchErrorMessage(error: unknown, ticker: string): string {
  if (error instanceof ApiError) {
    const detail = errorDetail(error);
    if (error.status === 403) {
      // Only the API's own reasons are matched; its text is never shown as is
      if (detail?.includes("isn't tracked yet")) {
        return `${ticker} isn't tracked yet, and your account can't start tracking new tickers. Ask an admin to add it.`;
      }
      if (detail === "This account is disabled") {
        return "Your account has been disabled. Ask an admin if you think this is a mistake.";
      }
      return "Your account doesn't have access to research. Ask an admin if you need it.";
    }
    if (error.status === 429) {
      return detail ?? "You've reached today's limit for adding new tickers. Try again tomorrow.";
    }
    if (error.status === 422) return `${ticker} isn't a valid ticker symbol.`;
    if (error.status === 404) return `Couldn't find a listed company for ${ticker}.`;
  }
  return "Something went wrong loading this page. Try again in a moment.";
}
