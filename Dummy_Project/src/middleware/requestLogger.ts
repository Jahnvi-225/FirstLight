import { Request, Response, NextFunction } from "express";
import { randomUUID } from "crypto";
import { logger, LogFields } from "../utils/logger";

declare global {
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace Express {
    interface Request {
      requestId: string;
      startTime: number;
    }
  }
}

/** Assign a request ID, time the request, and emit a structured JSON log line. */
export function requestLogger(req: Request, res: Response, next: NextFunction): void {
  req.requestId = (req.headers["x-request-id"] as string) || randomUUID();
  req.startTime = Date.now();
  res.setHeader("x-request-id", req.requestId);

  res.on("finish", () => {
    const durationMs = Date.now() - req.startTime;
    const fields: LogFields = {
      requestId: req.requestId,
      method: req.method,
      endpoint: req.route?.path ? `${req.baseUrl}${req.route.path}` : req.path,
      status: res.statusCode,
      durationMs,
    };
    const line = `${req.method} ${req.path} -> ${res.statusCode} (${durationMs}ms)`;
    if (res.statusCode >= 500) logger.error(line, fields);
    else if (res.statusCode >= 400) logger.warn(line, fields);
    else logger.info(line, fields);
  });

  next();
}
