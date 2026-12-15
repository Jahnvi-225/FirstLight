import { describe, it, expect } from "vitest";
import { register, httpRequestsTotal, setAppInfo, setActiveFaultsCount } from "../src/monitoring/metrics";

describe("metrics registry", () => {
  it("exposes prometheus text format", async () => {
    httpRequestsTotal.inc({ method: "GET", route: "/api/health", status: "200" });
    setAppInfo("1.0.0", "test-build", "abc123");
    setActiveFaultsCount(2);

    const text = await register.metrics();
    expect(text).toContain("shoppulse_http_requests_total");
    expect(text).toContain("shoppulse_app_info");
    expect(text).toContain('version="1.0.0"');
    expect(text).toContain("shoppulse_faults_active 2");
    expect(register.contentType).toContain("text/plain");
  });
});
