import { prisma } from "../database/instrumented";
import { logger } from "../utils/logger";
import {
  jobDuration,
  jobFailuresTotal,
  jobProcessedTotal,
  jobLastSuccess,
} from "../monitoring/metrics";
import { getJobFailureConfig } from "../fault-simulation/scenarios";

const POLL_INTERVAL_MS = 2000;
let timer: NodeJS.Timeout | null = null;
let running = false;

async function handleOrderFulfillment(payload: { orderId?: string }): Promise<void> {
  if (!payload.orderId) throw new Error("order_fulfillment requires orderId");
  const order = await prisma.order.findUnique({ where: { id: payload.orderId } });
  if (!order) throw new Error(`Order ${payload.orderId} not found`);
  if (order.status !== "PAID" && order.status !== "FULFILLING") {
    logger.info("fulfillment skipped - order not payable-state", { orderId: order.id, orderStatus: order.status });
    return;
  }
  await prisma.$transaction(async (tx) => {
    if (order.status === "PAID") {
      await tx.order.update({ where: { id: order.id }, data: { status: "FULFILLING" } });
      await tx.orderEvent.create({ data: { orderId: order.id, fromStatus: "PAID", toStatus: "FULFILLING", actor: "job-worker" } });
    }
    await tx.order.update({ where: { id: order.id }, data: { status: "SHIPPED" } });
    await tx.orderEvent.create({ data: { orderId: order.id, fromStatus: "FULFILLING", toStatus: "SHIPPED", actor: "job-worker", note: "Auto-fulfilled" } });
  });
}

async function handleInventoryReconcile(_payload: Record<string, unknown>): Promise<void> {
  // Demo reconcile: report negative-stock anomalies as a log line.
  const anomalies = await prisma.inventory.findMany({
    where: { quantity: { lt: 0 } },
    include: { product: { select: { sku: true } } },
  });
  if (anomalies.length > 0) {
    logger.warn("inventory reconcile found anomalies", { count: anomalies.length });
  }
}

const HANDLERS: Record<string, (payload: Record<string, unknown>) => Promise<void>> = {
  order_fulfillment: (p) => handleOrderFulfillment(p as { orderId?: string }),
  inventory_reconcile: handleInventoryReconcile,
};

async function processJob(job: { id: string; type: string; payload: unknown; attempts: number; maxAttempts: number; runAt: Date }): Promise<void> {
  const started = process.hrtime.bigint();
  const fault = getJobFailureConfig();
  const applies =
    !fault ||
    !Array.isArray(fault.jobTypes) ||
    fault.jobTypes.length === 0 ||
    fault.jobTypes.includes(job.type);

  try {
    if (applies && fault) {
      if (typeof fault.delayMs === "number" && fault.delayMs > 0) {
        await new Promise((r) => setTimeout(r, Math.min(fault.delayMs as number, 30000)));
      }
      const failRate = typeof fault.failRate === "number" ? fault.failRate : 0;
      if (failRate > 0 && Math.random() < failRate) {
        throw new Error(`Simulated job failure (jobFailure fault, attempt ${job.attempts + 1})`);
      }
    }

    const handler = HANDLERS[job.type];
    if (!handler) throw new Error(`No handler for job type ${job.type}`);
    await handler((job.payload ?? {}) as Record<string, unknown>);

    const durationSec = Number(process.hrtime.bigint() - started) / 1e9;
    await prisma.backgroundJob.update({
      where: { id: job.id },
      data: { status: "SUCCEEDED", attempts: { increment: 1 }, finishedAt: new Date() },
    });
    jobDuration.observe({ job_type: job.type, result: "success" }, durationSec);
    jobProcessedTotal.inc({ job_type: job.type, result: "success" });
    jobLastSuccess.set({ job_type: job.type }, Date.now() / 1000);
  } catch (err) {
    const durationSec = Number(process.hrtime.bigint() - started) / 1e9;
    const attempts = job.attempts + 1;
    const exhausted = attempts >= job.maxAttempts;
    const message = err instanceof Error ? err.message : "unknown";
    await prisma.backgroundJob.update({
      where: { id: job.id },
      data: {
        status: exhausted ? "FAILED" : "QUEUED",
        attempts: { increment: 1 },
        lastError: message,
        runAt: exhausted ? job.runAt : new Date(Date.now() + 5000),
      },
    });
    jobDuration.observe({ job_type: job.type, result: "failure" }, durationSec);
    jobProcessedTotal.inc({ job_type: job.type, result: "failure" });
    if (exhaustsFault(err) || exhausted) jobFailuresTotal.inc({ job_type: job.type });
    logger.error("background job failed", { jobId: job.id, type: job.type, attempts, exhausted, error: message });
  }
}

function exhaustsFault(err: unknown): boolean {
  return err instanceof Error && err.message.includes("Simulated job failure");
}

async function tick(): Promise<void> {
  if (running) return;
  running = true;
  try {
    const jobs = await prisma.backgroundJob.findMany({
      where: { status: "QUEUED", runAt: { lte: new Date() } },
      orderBy: { runAt: "asc" },
      take: 5,
    });
    for (const job of jobs) {
      await prisma.backgroundJob.update({
        where: { id: job.id },
        data: { status: "RUNNING", startedAt: new Date() },
      });
      await processJob({ ...job, attempts: job.attempts });
    }
  } catch (err) {
    // DB may be down (dbUnavailable fault) - log and retry next tick
    logger.warn("job worker tick failed", { error: err instanceof Error ? err.message : "unknown" });
  } finally {
    running = false;
  }
}

export function startJobWorker(): void {
  if (timer) return;
  timer = setInterval(() => void tick(), POLL_INTERVAL_MS);
  timer.unref();
  logger.info("background job worker started", { pollIntervalMs: POLL_INTERVAL_MS });
  void tick();
}

export function stopJobWorker(): void {
  if (timer) clearInterval(timer);
  timer = null;
}
