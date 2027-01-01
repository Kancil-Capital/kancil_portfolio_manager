import { describe, expect, test } from "bun:test";
import { authMessage, scrapeStreamUrl } from "./scrapeStream";

describe("scrapeStreamUrl", () => {
  test("http becomes ws, https becomes wss", () => {
    expect(scrapeStreamUrl("http://localhost:8000", "NVDA")).toBe(
      "ws://localhost:8000/api/research/NVDA/scrape-stream",
    );
    expect(scrapeStreamUrl("https://api.kancil.example", "NVDA")).toBe(
      "wss://api.kancil.example/api/research/NVDA/scrape-stream",
    );
  });

  test("a trailing slash on the base doesn't double up", () => {
    expect(scrapeStreamUrl("http://localhost:8000/", "NVDA")).toBe(
      "ws://localhost:8000/api/research/NVDA/scrape-stream",
    );
  });

  test("the ticker is escaped", () => {
    expect(scrapeStreamUrl("http://x", "^GSPC")).toBe("ws://x/api/research/%5EGSPC/scrape-stream");
  });

  test("the URL never carries a token", () => {
    expect(scrapeStreamUrl("http://x", "NVDA")).not.toContain("token");
  });
});

describe("authMessage", () => {
  test("is the first message the server expects", () => {
    expect(JSON.parse(authMessage("abc"))).toEqual({ type: "auth", token: "abc" });
  });
});
