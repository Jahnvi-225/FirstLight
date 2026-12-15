import { Prisma } from "@prisma/client";
import { prisma } from "./prisma";
import { logger } from "../utils/logger";
import {
  getDbUnavailableActive,
  getPoolSaturationLimit,
  getSlowQueryDelayMs,
} from "../fault-simulation/scenarios";
import { dbQueryDuration, dbPoolWaiting, dbQueriesTotal } from "../monitoring/metrics";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// --- bounded concurrency gate for poolSaturation fault ---
let inFlight = 0;
const waiters: Array<() => void> = [];

async function acquireGate(limit: number | null): Promise<void> {
  if (limit === null) return;
  if (inFlight < limit) {
    inFlight++;
    return;
  }
  dbPoolWaiting.inc();
  await new Promise<void>((resolve) => waiters.push(resolve));
  dbPoolWaiting.dec();
  inFlight++;
}

function releaseGate(limit: number | null): void {
  if (limit === null) return;
  inFlight--;
  const next = waiters.shift();
  if (next) next();
}

// --- fault gates + timing middleware ---
// Prisma v5 $use middleware intercepts every query (model ops and $queryRaw).
prisma.$use(async (params, next) => {
  const started = process.hrtime.bigint();
  const operation = `${params.model ?? "$raw"}.${params.action}`;

  // Scenario 3: database unavailable
  if (getDbUnavailableActive()) {
    dbQueriesTotal.inc({ result: "error" });
    throw new Prisma.PrismaClientKnownRequestError(
      "Database unavailable (simulated fault)",
      { code: "P1001", clientVersion: "shoppulse-fault" }
    );
  }

  // Scenario 5: bounded pool saturation gate
  const poolLimit = getPoolSaturationLimit();
  await acquireGate(poolLimit);

  try {
    // Scenario 4: slow query (bounded delay before hitting the DB)
    const slowMs = getSlowQueryDelayMs();
    if (slowMs > 0) {
      await sleep(slowMs);
    }

    const result = await next(params);
    dbQueriesTotal.inc({ result: "success" });
    return result;
  } catch (err) {
    dbQueriesTotal.inc({ result: "error" });
    throw err;
  } finally {
    releaseGate(poolLimit);
    const durationSec = Number(process.hrtime.bigint() - started) / 1e9;
    dbQueryDuration.observe({ operation }, durationSec);
  }
});

// --- health check helper (raw connectivity probe) ---
export async function checkDatabaseHealth(): Promise<{ ok: boolean; latencyMs: number; error?: string }> {
  const started = Date.now();
  try {
    await prisma.$queryRaw`SELECT 1`;
    return { ok: true, latencyMs: Date.now() - started };
  } catch (err) {
    return {
      ok: false,
      latencyMs: Date.now() - started,
      error: err instanceof Error ? err.message : "unknown",
    };
  }
}

export { prisma };
