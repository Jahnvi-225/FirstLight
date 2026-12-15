import { Router } from "express";
import { register } from "../../monitoring/metrics";
import { checkDatabaseHealth } from "../../database/instrumented";
import { config } from "../../config";

export const healthRouter = Router();

healthRouter.get("/health/live", (_req, res) => {
  res.json({ status: "ok", version: config.appVersion, buildId: config.buildId, gitSha: config.gitSha });
});

healthRouter.get("/health/ready", async (_req, res) => {
  const db = await checkDatabaseHealth();
  const ready = db.ok;
  res.status(ready ? 200 : 503).json({
    status: ready ? "ready" : "not_ready",
    checks: { database: db },
  });
});

healthRouter.get("/metrics", async (_req, res) => {
  res.setHeader("content-type", register.contentType);
  res.end(await register.metrics());
});

// App-level health under /api/health too (per spec)
healthRouter.get("/api/health", async (_req, res) => {
  const db = await checkDatabaseHealth();
  res.status(db.ok ? 200 : 503).json({
    status: db.ok ? "ok" : "degraded",
    service: "shoppulse-api",
    version: config.appVersion,
    buildId: config.buildId,
    gitSha: config.gitSha,
    checks: { database: db },
  });
});
