export const config = {
  env: process.env.NODE_ENV ?? "development",
  isProduction: process.env.NODE_ENV === "production",
  port: Number(process.env.PORT ?? 3000),
  appVersion: process.env.APP_VERSION ?? "0.0.0",
  buildId: process.env.BUILD_ID ?? "local",
  gitSha: process.env.GIT_SHA ?? "unknown",
  authSecret: process.env.AUTH_SECRET ?? "dev-secret",
  tokenTtlSeconds: Number(process.env.TOKEN_TTL_SECONDS ?? 3600),
  demoAdminToken: process.env.DEMO_ADMIN_TOKEN ?? "demo-admin-token",
  maxDbDelayMs: Number(process.env.FAULT_MAX_DB_DELAY_MS ?? 2000),
  paymentServiceUrl: process.env.PAYMENT_SERVICE_URL ?? "http://localhost:4000",
  databaseUrl: process.env.DATABASE_URL ?? "",
};
