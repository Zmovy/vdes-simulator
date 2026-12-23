import { describe, expect, it } from "vitest";
import { buildJobWsUrl } from "./ws";

describe("buildJobWsUrl (dynamic host & protocol adaptation)", () => {
  it("uses ws:// and current host:port for dynamic ephemeral desktop ports", () => {
    expect(
      buildJobWsUrl("job-123", { protocol: "http:", host: "127.0.0.1:54321" })
    ).toBe("ws://127.0.0.1:54321/api/v1/ws/jobs/job-123");
  });

  it("uses wss:// when served over HTTPS", () => {
    expect(
      buildJobWsUrl("job/with space", { protocol: "https:", host: "vdes.local:8443" })
    ).toBe("wss://vdes.local:8443/api/v1/ws/jobs/job%2Fwith%20space");
  });

  it("never falls back to hardcoded localhost:8000 when host is absent", () => {
    const url = buildJobWsUrl("job-empty", { protocol: "http:", host: "" });
    expect(url).not.toContain("8000");
    expect(url).toBe("/api/v1/ws/jobs/job-empty");
  });
});
