import { Request, Response, NextFunction } from "express";
import { verifyToken } from "../utils/auth";
import { HttpError } from "./errorHandler";

declare global {
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace Express {
    interface Request {
      user?: { id: string; role: string };
    }
  }
}

export function requireAuth(req: Request, _res: Response, next: NextFunction): void {
  const header = req.headers.authorization;
  if (!header?.startsWith("Bearer ")) {
    return next(new HttpError(401, "Missing bearer token"));
  }
  const payload = verifyToken(header.slice(7));
  if (!payload) {
    return next(new HttpError(401, "Invalid or expired token"));
  }
  req.user = { id: payload.sub, role: payload.role };
  next();
}

export function optionalAuth(req: Request, _res: Response, next: NextFunction): void {
  const header = req.headers.authorization;
  if (header?.startsWith("Bearer ")) {
    const payload = verifyToken(header.slice(7));
    if (payload) req.user = { id: payload.sub, role: payload.role };
  }
  next();
}
