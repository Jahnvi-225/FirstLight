import express from "express";
import { requestLogger } from "./middleware/requestLogger";
import { metricsMiddleware } from "./middleware/metrics";
import { faultInjectionMiddleware } from "./middleware/faultInjection";
import { errorHandler, notFoundHandler } from "./middleware/errorHandler";
import { healthRouter } from "./modules/health/routes";
import { usersRouter } from "./modules/users/routes";
import { productsRouter } from "./modules/products/routes";
import { ordersRouter } from "./modules/orders/routes";
import { paymentsRouter } from "./modules/payments/routes";
import { jobsRouter } from "./modules/jobs/routes";
import { faultRouter } from "./fault-simulation/routes";
import { docsRouter } from "./modules/docs/routes";
import { config } from "./config";
import { setAppInfo } from "./monitoring/metrics";
import { logger } from "./utils/logger";

export function createApp() {
  const app = express();
  app.disable("x-powered-by");
  app.use(express.json({ limit: "256kb" }));

  setAppInfo(config.appVersion, config.buildId, config.gitSha);

  app.use(requestLogger);
  app.use(metricsMiddleware);
  app.use(faultInjectionMiddleware);

  app.use(healthRouter); // /health/live /health/ready /metrics /api/health
  app.use("/api/users", usersRouter);
  app.use("/api/products", productsRouter);
  app.use("/api/orders", ordersRouter);
  app.use("/api/payments", paymentsRouter);
  app.use("/api/jobs", jobsRouter);
  app.use("/__demo/faults", faultRouter);
  app.use("/api/docs", docsRouter);

  app.use(notFoundHandler);
  app.use(errorHandler);

  logger.info("app initialized", { version: config.appVersion, buildId: config.buildId, gitSha: config.gitSha, env: config.env });
  return app;
}
