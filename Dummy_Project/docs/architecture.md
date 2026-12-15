# ShopPulse Architecture

## Overview

ShopPulse is a single-process Node.js/TypeScript API backed by PostgreSQL, plus a standalone mock payment service and an observability stack. It is deliberately **not** microservices — one API container, one DB, one tiny payment mock — so incidents are easy to reason about and reproduce.

```
                        ┌────────────────────────────────────────────┐
                        │              Docker network                 │
                        │                                            │
  Prometheus ──scrape──▶│  ┌──────────┐    ┌───────────────┐          │
  Grafana ──query──────▶│  │ shoppulse│───▶│  PostgreSQL   │          │
  (dashboards)          │  │    api   │    │  (prisma)     │          │
  Alloy ──logs─────────▶│  └────┬─────┘    └───────┬───────┘          │
  cAdvisor ────────────▶│       │                  │                  │
  postgres-exporter ───▶│       │            ┌─────┴──────┐           │
                        │       ▼            │ postgres-  │           │
                        │  ┌──────────┐      │  exporter  │           │
                        │  │ payment  │      └────────────┘           │
                        │  │ (mock)   │                               │
                        │  └──────────┘                               │
                        │                                            │
                        │  Loki ◀── Alloy ◀── container logs         │
                        └────────────────────────────────────────────┘
```

## Application layers (`src/`)

| Path | Responsibility |
|---|---|
| `app.ts` / `server.ts` | Express wiring, graceful shutdown, job worker bootstrap |
| `config/` | Env-driven config (single source of truth) |
| `modules/users` | Register / login / profile / list (HMAC-signed tokens, scrypt passwords) |
| `modules/products` | CRUD-lite + inventory updates + search |
| `modules/orders` | Order lifecycle: PENDING → PAID → FULFILLING → SHIPPED → DELIVERED, CANCELLED/FAILED; `OrderEvent` history |
| `modules/health` | `/health/live`, `/health/ready`, `/api/health`, `/metrics` |
| `services/payment.service.ts` | HTTP client for mock payment service + payment metrics |
| `services/job.worker.ts` | Polls `BackgroundJob` table; fulfills orders; fault-aware |
| `database/instrumented.ts` | Prisma `$use` middleware: fault gates (dbUnavailable, slowQuery, poolSaturation) + query timing |
| `middleware/` | request logging, Prometheus HTTP metrics, auth, fault injection (apiFailure/apiLatency), error handling |
| `fault-simulation/` | `faultStore` (in-memory state + TTL), `scenarios` (fault → behavior mapping), `routes` (`/__demo/faults`) |
| `monitoring/metrics.ts` | prom-client registry: HTTP, DB, jobs, payments, faults, build info |
| `utils/` | JSON logger, auth helpers |

## Request flow

1. `requestLogger` assigns `x-request-id`, starts timer.
2. `metricsMiddleware` records duration/status on `finish`.
3. `faultInjectionMiddleware` may short-circuit (apiFailure) or delay (apiLatency). Skips `/__demo`, `/metrics`, health.
4. Route handler → service → `prisma` (instrumented: fault gates + timing).
5. `errorHandler` normalizes errors to `{ error: { code, message, details? } }`.

## Order lifecycle

```
POST /api/orders
  └─ validate stock → create Order(PENDING) + reserve inventory (tx)
  └─ chargePayment() ──▶ mock-payment-service /charge
       ├─ success → Order(PAID), deduct stock, enqueue order_fulfillment job
       └─ failure → Order(FAILED), release reservations, HTTP 402
job.worker (every 2s)
  └─ order_fulfillment: PAID → FULFILLING → SHIPPED (+ OrderEvents)
PATCH /api/orders/:id/status (admin) → validated state transitions
POST /api/orders/:id/cancel → restock + CANCELLED
```

## Fault injection points

| Fault | Injection point |
|---|---|
| apiFailure | `middleware/faultInjection.ts` (pre-route) |
| apiLatency | same middleware (`setTimeout` before `next()`) |
| dbUnavailable | `database/instrumented.ts` Prisma `$use` middleware |
| slowQuery | same middleware — bounded `sleep` before query |
| poolSaturation | same middleware — in-app semaphore (max N concurrent) |
| paymentFailure | `services/payment.service.ts` — before HTTP call |
| deploymentRegression | `modules/orders/service.ts` — enables illegal PENDING→SHIPPED transition |
| jobFailure | `services/job.worker.ts` — failRate/delay/jobTypes |
| containerFailure | external: `docker compose stop api` (documented, not API-controlled) |
| resourceSpike | external: `docker compose --profile stress up stress` (bounded container) |

## Data model (Prisma)

`User 1─* Order 1─* OrderItem *─1 Product 1─1 Inventory`, `Order 1─* OrderEvent`, `BackgroundJob` (standalone queue table). Indexes on FKs, status, timestamps, and search fields. See `prisma/schema.prisma`.

## Design constraints (intentional)

- Fault state is **in-memory** — single API replica, perfect for demos; documented limitation.
- Fault endpoints return **404 in production** and require a separate demo token.
- No fault allows shell/SQL execution; all are predefined scenarios with bounded parameters.
- High-cardinality labels (user/order IDs) are never used in metrics.
