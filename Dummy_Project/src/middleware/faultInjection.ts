import { Request, Response, NextFunction } from "express";
import { config } from "../config";
import { getApiFailureConfig, getApiLatencyMs } from "../fault-simulation/scenarios";
import { pathMatchesAny } from "../fault-simulation/faultStore";
import { faultStore } from "../fault-simulation/faultStore";
import { logger } from "../utils/logger";

/**
 * Applies fault-injection scenarios 1 & 2:
 *  - apiFailure: controlled HTTP error responses on selected routes
 *  - apiLatency: artificial 5-10s delays on selected routes
 * Entirely inert when no faults are active.
 */
export function faultInjectionMiddleware(req: Request, res: Response, next: NextFunction): void {
  const path = req.path;

  // Never fault the demo/metrics endpoints themselves, and never in production.
  if (config.isProduction) return next();
  if (path.startsWith("/__demo") || path === "/metrics" || path === "/health/live" || path === "/health/ready") {
    return next();
  }

  const failure = faultStore.get("apiFailure");
  if (failure && pathMatchesAny(failure.config.routes as string[] | undefined, path)) {
    const status = getApiFailureConfig()?.statusCode ?? 500;
    logger.warn("api failure fault triggered", {
      requestId: req.requestId,
      endpoint: path,
      injectedStatus: status,
    });
    res.status(status).json({
      error: {
        code: "SIMULATED_FAILURE",
        message: "This endpoint is failing due to an active demo fault (apiFailure).",
      },
    });
    return;
  }

  const latencyMs = getApiLatencyMs(path);
  if (latencyMs > 0) {
    logger.warn("api latency fault triggered", {
      requestId: req.requestId,
      endpoint: path,
      delayMs: latencyMs,
    });
    setTimeout(next, latencyMs);
    return;
  }

  next();
}
