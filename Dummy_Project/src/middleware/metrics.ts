import { Request, Response, NextFunction } from "express";
import {
  httpRequestsTotal,
  httpRequestDuration,
  httpErrorsTotal,
} from "../monitoring/metrics";

/** Low-cardinality route label: use the matched route pattern, not the raw URL. */
function routeLabel(req: Request): string {
  const base = req.baseUrl ?? "";
  const path = req.route?.path;
  if (path) return `${base}${path}` || "/";
  return req.path === "/" ? "/" : "unmatched";
}

export function metricsMiddleware(req: Request, res: Response, next: NextFunction): void {
  const start = process.hrtime.bigint();
  res.on("finish", () => {
    const route = routeLabel(req);
    const durationSec = Number(process.hrtime.bigint() - start) / 1e9;
    const status = String(res.statusCode);
    httpRequestsTotal.inc({ method: req.method, route, status });
    httpRequestDuration.observe({ method: req.method, route }, durationSec);
    if (res.statusCode >= 500) {
      httpErrorsTotal.inc({ route });
    }
  });
  next();
}
