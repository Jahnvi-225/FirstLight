import { Registry, Counter, Histogram, Gauge, collectDefaultMetrics } from "prom-client";

export const register = new Registry();
collectDefaultMetrics({ register, prefix: "shoppulse_" });

export const httpRequestsTotal = new Counter({
  name: "shoppulse_http_requests_total",
  help: "Total HTTP requests",
  labelNames: ["method", "route", "status"],
  registers: [register],
});

export const httpRequestDuration = new Histogram({
  name: "shoppulse_http_request_duration_seconds",
  help: "HTTP request duration in seconds",
  labelNames: ["method", "route"],
  buckets: [0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
  registers: [register],
});

export const httpErrorsTotal = new Counter({
  name: "shoppulse_http_errors_total",
  help: "Total HTTP 5xx responses",
  labelNames: ["route"],
  registers: [register],
});

export const dbQueryDuration = new Histogram({
  name: "shoppulse_db_query_duration_seconds",
  help: "Database query duration in seconds",
  labelNames: ["operation"],
  buckets: [0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5],
  registers: [register],
});

export const dbPoolWaiting = new Gauge({
  name: "shoppulse_db_pool_waiting_queries",
  help: "Queries currently waiting on the fault-simulation concurrency gate",
  registers: [register],
});

export const dbQueriesTotal = new Counter({
  name: "shoppulse_db_queries_total",
  help: "Total database queries executed",
  labelNames: ["result"], // success | error
  registers: [register],
});

export const jobDuration = new Histogram({
  name: "shoppulse_job_duration_seconds",
  help: "Background job processing duration",
  labelNames: ["job_type", "result"],
  buckets: [0.01, 0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30],
  registers: [register],
});

export const jobFailuresTotal = new Counter({
  name: "shoppulse_job_failures_total",
  help: "Total background job failures",
  labelNames: ["job_type"],
  registers: [register],
});

export const jobProcessedTotal = new Counter({
  name: "shoppulse_jobs_processed_total",
  help: "Total background jobs processed",
  labelNames: ["job_type", "result"],
  registers: [register],
});

export const jobLastSuccess = new Gauge({
  name: "shoppulse_job_last_success_timestamp_seconds",
  help: "Unix timestamp of last successful job per type",
  labelNames: ["job_type"],
  registers: [register],
});

export const paymentRequestsTotal = new Counter({
  name: "shoppulse_payment_requests_total",
  help: "Payment service requests",
  labelNames: ["result"], // success | failure
  registers: [register],
});

export const paymentFailuresTotal = new Counter({
  name: "shoppulse_payment_failures_total",
  help: "Payment service request failures",
  registers: [register],
});

export const paymentDuration = new Histogram({
  name: "shoppulse_payment_duration_seconds",
  help: "Payment service request duration",
  buckets: [0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5],
  registers: [register],
});

export const activeFaults = new Gauge({
  name: "shoppulse_faults_active",
  help: "Number of currently active fault scenarios",
  registers: [register],
});

export const appInfo = new Gauge({
  name: "shoppulse_app_info",
  help: "Application build information",
  labelNames: ["version", "build_id", "git_sha"],
  registers: [register],
});

export function setAppInfo(version: string, buildId: string, gitSha: string): void {
  appInfo.set({ version, build_id: buildId, git_sha: gitSha }, 1);
}

export function setActiveFaultsCount(n: number): void {
  activeFaults.set(n);
}
