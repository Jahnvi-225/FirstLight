import { Router, Request, Response, NextFunction } from "express";
import { timingSafeEqual } from "crypto";
import { config } from "../config";
import { faultStore, VALID_FAULTS, type FaultName } from "./faultStore";
import { FAULT_SCENARIOS } from "./scenarios";
import { setActiveFaultsCount } from "../monitoring/metrics";
import { logger } from "../utils/logger";

export const faultRouter = Router();

function updateGauge(): void {
  setActiveFaultsCount(faultStore.list().length);
}

/** Demo admin token check. Entire router is 404 in production. */
function demoGuard(req: Request, res: Response, next: NextFunction): void {
  if (config.isProduction) {
    res.status(404).json({ error: { code: "NOT_FOUND", message: "Not found" } });
    return;
  }
  const header = req.headers.authorization ?? "";
  const token = header.startsWith("Bearer ") ? header.slice(7) : "";
  const expected = config.demoAdminToken;
  const a = Buffer.from(token);
  const b = Buffer.from(expected);
  if (!token || a.length !== b.length || !timingSafeEqual(a, b)) {
    logger.warn("fault endpoint unauthorized", { requestId: req.requestId, endpoint: req.path });
    res.status(401).json({ error: { code: "UNAUTHORIZED", message: "Invalid demo admin token" } });
    return;
  }
  next();
}

faultRouter.use(demoGuard);

// GET /__demo/faults - list active faults and available scenarios
faultRouter.get("/", (_req, res) => {
  updateGauge();
  res.json({
    data: {
      active: faultStore.list(),
      scenarios: FAULT_SCENARIOS,
      notes: {
        containerFailure: "Not controllable via API. Use: docker compose stop api / docker compose start api",
        resourceSpike: "Optional bounded stress container: docker compose --profile stress up stress",
      },
    },
  });
});

// POST /__demo/faults - activate a fault
// body: { name, config?, ttlSeconds? }
faultRouter.post("/", (req, res, next) => {
  try {
    const { name, config: faultConfig, ttlSeconds } = req.body ?? {};
    if (!VALID_FAULTS.includes(name)) {
      return res.status(400).json({
        error: {
          code: "VALIDATION_ERROR",
          message: `Unknown fault "${name}". Valid: ${VALID_FAULTS.join(", ")}`,
        },
      });
    }
    const ttl = ttlSeconds === undefined || ttlSeconds === null ? null : Number(ttlSeconds);
    if (ttl !== null && (!Number.isFinite(ttl) || ttl <= 0 || ttl > 3600)) {
      return res.status(400).json({ error: { code: "VALIDATION_ERROR", message: "ttlSeconds must be 1-3600" } });
    }
    const entry = faultStore.activate(
      name as FaultName,
      (faultConfig ?? {}) as Record<string, unknown>,
      ttl === null ? null : ttl * 1000,
      "demo-admin"
    );
    updateGauge();
    res.status(201).json({ data: entry });
  } catch (e) {
    next(e);
  }
});

// POST /__demo/faults/reset - clear all faults
faultRouter.post("/reset", (req, res) => {
  const cleared = faultStore.reset("demo-admin");
  updateGauge();
  res.json({ data: { cleared } });
});

// DELETE /__demo/faults/:name - deactivate one fault
faultRouter.delete("/:name", (req, res) => {
  const name = req.params.name as FaultName;
  if (!VALID_FAULTS.includes(name)) {
    return res.status(400).json({ error: { code: "VALIDATION_ERROR", message: `Unknown fault "${name}"` } });
  }
  const removed = faultStore.deactivate(name, "demo-admin");
  updateGauge();
  res.json({ data: { name, removed } });
});
