import { describe, expect, test } from "bun:test";

import { ApiError, errorDetail, researchErrorMessage, shouldRetry } from "@/lib/apiError";

describe("errorDetail", () => {
  test("reads the detail text only", () => {
    expect(errorDetail(new ApiError(403, '{"detail":"nope"}'))).toBe("nope");
    expect(errorDetail(new ApiError(422, '{"detail":[{"msg":"x"}]}'))).toBeNull();
    expect(errorDetail(new ApiError(500, "<html>"))).toBeNull();
  });
});

describe("shouldRetry", () => {
  test("a 401 is retried: the token may have just been refreshed", () => {
    expect(shouldRetry(new ApiError(401, "{}"))).toBe(true);
  });

  test.each([403, 404, 422, 429])("a %i is a refusal, not worth asking again", (status) => {
    expect(shouldRetry(new ApiError(status, "{}"))).toBe(false);
  });

  test.each([500, 502, 503])("a %i may pass", (status) => {
    expect(shouldRetry(new ApiError(status, "{}"))).toBe(true);
  });

  test("a network failure is retried", () => {
    expect(shouldRetry(new TypeError("Failed to fetch"))).toBe(true);
  });
});

describe("researchErrorMessage", () => {
  test("a symbol nobody tracks, for someone who can't start tracking it", () => {
    const e = new ApiError(403, `{"detail":"'XYZ' isn't tracked yet, and adding tickers needs tickers.create"}`);
    expect(researchErrorMessage(e, "XYZ")).toBe(
      "XYZ isn't tracked yet, and your account can't start tracking new tickers. Ask an admin to add it.");
  });

  test("over the daily cap shows the API's text", () => {
    const e = new ApiError(429, '{"detail":"You can add up to 5 new tickers a day. Try again tomorrow."}');
    expect(researchErrorMessage(e, "XYZ")).toBe("You can add up to 5 new tickers a day. Try again tomorrow.");
    expect(researchErrorMessage(new ApiError(429, "{}"), "XYZ")).toContain("today's limit");
  });

  test("other 403s say what actually happened", () => {
    expect(researchErrorMessage(new ApiError(403, '{"detail":"This account is disabled"}'), "NVDA"))
      .toBe("Your account has been disabled. Ask an admin if you think this is a mistake.");
    for (const body of ['{"detail":"Missing permission: research.read"}', "{}"]) {
      expect(researchErrorMessage(new ApiError(403, body), "NVDA"))
        .toBe("Your account doesn't have access to research. Ask an admin if you need it.");
    }
  });

  test("a bad symbol and an unknown one", () => {
    expect(researchErrorMessage(new ApiError(422, "{}"), "NV DA")).toBe("NV DA isn't a valid ticker symbol.");
    expect(researchErrorMessage(new ApiError(404, "{}"), "ZZZZ")).toBe("Couldn't find a listed company for ZZZZ.");
  });

  test("never shows raw API text for anything else", () => {
    const raw = researchErrorMessage(new ApiError(500, '{"detail":"boom"}'), "XYZ");
    expect(raw).toBe("Something went wrong loading this page. Try again in a moment.");
    expect(researchErrorMessage(new TypeError("Failed to fetch"), "XYZ")).toBe(raw);
  });
});
