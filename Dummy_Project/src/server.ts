import { createApp } from "./app";
import { config } from "./config";
import { startJobWorker } from "./services/job.worker";
import { prisma } from "./database/instrumented";
import { logger } from "./utils/logger";

const app = createApp();

const server = app.listen(config.port, () => {
  logger.info("shoppulse api listening", { port: config.port });
});

startJobWorker();

async function shutdown(signal: string): Promise<void> {
  logger.info("shutting down", { signal });
  server.close();
  await prisma.$disconnect();
  process.exit(0);
}

process.on("SIGTERM", () => void shutdown("SIGTERM"));
process.on("SIGINT", () => void shutdown("SIGINT"));
