import { config } from "../config";
import { faultStore, pathMatchesAny, type FaultConfig } from "./faultStore";

export interface FaultDescriptor {
  name: string;
  description: string;
  configSchema: Record<string, string>;
  example: Record<string, unknown>;
}

export const FAULT_SCENARIOS: FaultDescriptor[] = [
  {
    name: "apiFailure",
    description: "Selected API endpoints return controlled HTTP 500 errors.",
    configSchema: {
      routes: "string[] - route patterns, e.g. [/api/orders, /api/products/:id]. Omit for all.",
      statusCode: "number - HTTP status to return (default 500)",
    },
    example: { routes: ["/api/orders"], statusCode: 500 },
  },
  {
    name: "apiLatency",
    description: "Artificial delay of 5-10s on selected endpoints.",
    configSchema: {
      routes: "string[] - route patterns. Omit for all.",
      delayMs: "number - delay in ms, clamped to 500-10000",
    },
    example: { routes: ["/api/products"], delayMs: 7000 },
  },
  {
    name: "dbUnavailable",
    description:
      "All database queries fail (simulates DB outage at app level). For a real Postgres stop use docker compose stop db.",
    configSchema: {},
    example: {},
  },
  {
    name: "slowQuery",
    description: "Every Prisma query is delayed before execution. Delay is strictly capped.",
    configSchema: {
      delayMsPerQuery: `number - ms per query, clamped to 0-${config.maxDbDelayMs}`,
    },
    example: { delayMsPerQuery: 1500 },
  },
  {
    name: "poolSaturation",
    description:
      "Bounds concurrent DB queries through an in-app semaphore; extra queries wait. Does not exhaust real Postgres connections.",
    configSchema: {
      maxConcurrent: "number - max concurrent queries allowed through the gate (default 2)",
    },
    example: { maxConcurrent: 2 },
  },
  {
    name: "paymentFailure",
    description: "Mock payment service calls fail in a controlled way.",
    configSchema: {
      mode: "unavailable | error500 | timeout - how the payment call fails",
    },
    example: { mode: "unavailable" },
  },
  {
    name: "deploymentRegression",
    description:
      "Enables a simulated buggy-release feature flag (e.g. broken order status transitions). Pair with APP_VERSION/BUILD_ID/GIT_SHA.",
    configSchema: {},
    example: {},
  },
  {
    name: "jobFailure",
    description: "Background order-processing jobs fail, retry, or run delayed.",
    configSchema: {
      jobTypes: "string[] - e.g. [order_fulfillment]. Omit for all.",
      failRate: "number 0..1 - probability a job attempt fails",
      delayMs: "number - extra delay before running a job",
    },
    example: { jobTypes: ["order_fulfillment"], failRate: 1, delayMs: 0 },
  },
];

// ---- helpers used by middleware/services ----

export function getApiFailureConfig(): { statusCode: number } | null {
  const f = faultStore.get("apiFailure");
  if (!f) return null;
  return { statusCode: typeof f.config.statusCode === "number" ? f.config.statusCode : 500 };
}

export function getApiLatencyMs(path: string): number {
  const f = faultStore.get("apiLatency");
  if (!f) return 0;
  if (!pathMatchesAny(f.config.routes as string[] | undefined, path)) return 0;
  const d = typeof f.config.delayMs === "number" ? f.config.delayMs : 7000;
  return Math.min(Math.max(d, 500), 10000);
}

export function getSlowQueryDelayMs(): number {
  const f = faultStore.get("slowQuery");
  if (!f) return 0;
  const d = typeof f.config.delayMsPerQuery === "number" ? f.config.delayMsPerQuery : 1000;
  return Math.min(Math.max(d, 0), config.maxDbDelayMs);
}

export function getPoolSaturationLimit(): number | null {
  const f = faultStore.get("poolSaturation");
  if (!f) return null;
  const m = typeof f.config.maxConcurrent === "number" ? f.config.maxConcurrent : 2;
  return Math.max(1, Math.min(m, 10));
}

export function getPaymentFailureMode(): string | null {
  const f = faultStore.get("paymentFailure");
  if (!f) return null;
  return (f.config.mode as string) ?? "unavailable";
}

export function getJobFailureConfig(): FaultConfig | null {
  return faultStore.get("jobFailure")?.config ?? null;
}

export function isDeploymentRegressionActive(): boolean {
  return faultStore.isActive("deploymentRegression");
}

export function getDbUnavailableActive(): boolean {
  return faultStore.isActive("dbUnavailable");
}
