/**
 * Integration tests - require a running stack.
 * Run with: RUN_INTEGRATION=1 APP_BASE_URL=http://localhost:3000 npm test
 * (against `docker compose up -d` or `npm run dev` with a database)
 */
import { describe, it, expect, beforeAll } from "vitest";

const BASE = process.env.APP_BASE_URL ?? "http://localhost:3000";
const DEMO_TOKEN = process.env.DEMO_ADMIN_TOKEN ?? "demo-admin-token";
const RUN = process.env.RUN_INTEGRATION === "1";

async function api(path: string, opts: RequestInit = {}) {
  const res = await fetch(`${BASE}${path}`, {
    ...opts,
    headers: { "content-type": "application/json", ...(opts.headers ?? {}) },
  });
  return { status: res.status, body: await res.json().catch(() => null) };
}

describe.skipIf(!RUN)("ShopPulse API integration", () => {
  let token = "";

  beforeAll(async () => {
    // login as seeded admin
    const res = await api("/api/users/login", {
      method: "POST",
      body: JSON.stringify({ email: "admin@shoppulse.demo", password: "admin-password" }),
    });
    expect(res.status).toBe(200);
    token = res.body.data.token;
  });

  it("GET /health/live returns ok", async () => {
    const res = await api("/health/live");
    expect(res.status).toBe(200);
    expect(res.body.status).toBe("ok");
  });

  it("GET /health/ready returns ready", async () => {
    const res = await api("/health/ready");
    expect(res.status).toBe(200);
    expect(res.body.checks.database.ok).toBe(true);
  });

  it("GET /metrics exposes prometheus format", async () => {
    const res = await fetch(`${BASE}/metrics`);
    const text = await res.text();
    expect(text).toContain("shoppulse_http_requests_total");
  });

  it("GET /api/products lists seeded products", async () => {
    const res = await api("/api/products?pageSize=5");
    expect(res.status).toBe(200);
    expect(res.body.data.data.length).toBeGreaterThan(0);
  });

  it("GET /api/users requires auth", async () => {
    const res = await api("/api/users");
    expect(res.status).toBe(401);
  });

  it("GET /api/users works with token", async () => {
    const res = await api("/api/users?pageSize=5", { headers: { authorization: `Bearer ${token}` } });
    expect(res.status).toBe(200);
    expect(res.body.data.data.length).toBeGreaterThan(0);
  });

  it("POST /api/orders creates and pays an order", async () => {
    const products = await api("/api/products?pageSize=1");
    const productId = products.body.data.data[0].id;
    const res = await api("/api/orders", {
      method: "POST",
      headers: { authorization: `Bearer ${token}` },
      body: JSON.stringify({ items: [{ productId, quantity: 1 }] }),
    });
    expect(res.status).toBe(201);
    expect(["PAID", "FULFILLING", "SHIPPED"]).toContain(res.body.data.status);
  });

  it("fault endpoints require demo token", async () => {
    const res = await api("/__demo/faults");
    expect(res.status).toBe(401);
  });

  it("can activate and reset apiFailure fault", async () => {
    const act = await api("/__demo/faults", {
      method: "POST",
      headers: { authorization: `Bearer ${DEMO_TOKEN}` },
      body: JSON.stringify({ name: "apiFailure", config: { routes: ["/api/products"] } }),
    });
    expect(act.status).toBe(201);

    const fail = await api("/api/products");
    expect(fail.status).toBe(500);

    const reset = await api("/__demo/faults/reset", {
      method: "POST",
      headers: { authorization: `Bearer ${DEMO_TOKEN}` },
    });
    expect(reset.status).toBe(200);

    const ok = await api("/api/products");
    expect(ok.status).toBe(200);
  });

  it("apiLatency fault delays responses", async () => {
    await api("/__demo/faults", {
      method: "POST",
      headers: { authorization: `Bearer ${DEMO_TOKEN}` },
      body: JSON.stringify({ name: "apiLatency", config: { routes: ["/api/products"], delayMs: 500 }, ttlSeconds: 60 }),
    });
    const start = Date.now();
    const res = await api("/api/products");
    expect(Date.now() - start).toBeGreaterThanOrEqual(400);
    expect(res.status).toBe(200);
    await api("/__demo/faults/reset", { method: "POST", headers: { authorization: `Bearer ${DEMO_TOKEN}` } });
  });
});
