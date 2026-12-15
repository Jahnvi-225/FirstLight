import { describe, it, expect, beforeEach } from "vitest";
import { faultStore, routeMatches, pathMatchesAny, VALID_FAULTS } from "../src/fault-simulation/faultStore";

describe("faultStore", () => {
  beforeEach(() => {
    faultStore.reset("test");
  });

  it("activates and lists faults", () => {
    faultStore.activate("apiFailure", { routes: ["/api/orders"] }, null, "tester");
    const active = faultStore.list();
    expect(active).toHaveLength(1);
    expect(active[0].name).toBe("apiFailure");
    expect(faultStore.isActive("apiFailure")).toBe(true);
  });

  it("expires faults after ttl", async () => {
    faultStore.activate("slowQuery", { delayMsPerQuery: 10 }, 30, "tester");
    expect(faultStore.isActive("slowQuery")).toBe(true);
    await new Promise((r) => setTimeout(r, 60));
    expect(faultStore.isActive("slowQuery")).toBe(false);
  });

  it("reset clears everything", () => {
    faultStore.activate("apiLatency", {}, null, "tester");
    faultStore.activate("paymentFailure", { mode: "error500" }, null, "tester");
    const cleared = faultStore.reset("tester");
    expect(cleared).toHaveLength(2);
    expect(faultStore.list()).toHaveLength(0);
  });

  it("deactivate removes single fault", () => {
    faultStore.activate("dbUnavailable", {}, null, "tester");
    expect(faultStore.deactivate("dbUnavailable", "tester")).toBe(true);
    expect(faultStore.isActive("dbUnavailable")).toBe(false);
  });

  it("re-activating replaces config", () => {
    faultStore.activate("apiLatency", { delayMs: 5000 }, null, "tester");
    faultStore.activate("apiLatency", { delayMs: 8000 }, null, "tester");
    const f = faultStore.get("apiLatency");
    expect(f?.config.delayMs).toBe(8000);
    expect(faultStore.list()).toHaveLength(1);
  });
});

describe("routeMatches", () => {
  it("matches exact routes", () => {
    expect(routeMatches("/api/orders", "/api/orders")).toBe(true);
    expect(routeMatches("/api/orders", "/api/users")).toBe(false);
  });

  it("matches :param segments", () => {
    expect(routeMatches("/api/orders/:id", "/api/orders/abc123")).toBe(true);
    expect(routeMatches("/api/orders/:id", "/api/orders/abc/items")).toBe(false);
  });
});

describe("pathMatchesAny", () => {
  it("empty patterns match everything", () => {
    expect(pathMatchesAny(undefined, "/anything")).toBe(true);
    expect(pathMatchesAny([], "/anything")).toBe(true);
  });

  it("matches any pattern in list", () => {
    expect(pathMatchesAny(["/api/orders", "/api/products/:id"], "/api/products/xyz")).toBe(true);
    expect(pathMatchesAny(["/api/orders"], "/api/users")).toBe(false);
  });
});

describe("VALID_FAULTS", () => {
  it("contains all documented scenarios", () => {
    for (const name of [
      "apiFailure",
      "apiLatency",
      "dbUnavailable",
      "slowQuery",
      "poolSaturation",
      "paymentFailure",
      "deploymentRegression",
      "jobFailure",
    ]) {
      expect(VALID_FAULTS).toContain(name);
    }
  });
});
