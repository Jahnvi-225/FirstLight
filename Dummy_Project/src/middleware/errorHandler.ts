import { Request, Response, NextFunction } from "express";
import { ZodError } from "zod";
import { logger } from "../utils/logger";

export class HttpError extends Error {
  constructor(
    public statusCode: number,
    message: string,
    public details?: unknown
  ) {
    super(message);
    this.name = "HttpError";
  }
}

export function notFoundHandler(_req: Request, res: Response): void {
  res.status(404).json({ error: { code: "NOT_FOUND", message: "Route not found" } });
}

export function errorHandler(err: unknown, req: Request, res: Response, _next: NextFunction): void {
  if (err instanceof ZodError) {
    res.status(400).json({
      error: {
        code: "VALIDATION_ERROR",
        message: "Request validation failed",
        details: err.errors.map((e) => ({ path: e.path.join("."), message: e.message })),
      },
    });
    return;
  }
  if (err instanceof HttpError) {
    res.status(err.statusCode).json({
      error: { code: "HTTP_ERROR", message: err.message, details: err.details },
    });
    return;
  }
  const message = err instanceof Error ? err.message : "Unknown error";
  logger.error("unhandled error", {
    requestId: req.requestId,
    endpoint: req.path,
    error: message,
    stack: err instanceof Error ? err.stack : undefined,
  });
  res.status(500).json({ error: { code: "INTERNAL_ERROR", message: "Internal server error" } });
}
