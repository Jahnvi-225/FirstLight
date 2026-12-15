# Fault Simulation Guide

Fault endpoints: `/__demo/faults` — require `Authorization: Bearer $DEMO_ADMIN_TOKEN` (default `demo-admin-token`), disabled (404) when `NODE_ENV=production`.

```bash
export AUTH="authorization: Bearer demo-admin-token"
BASE=http://localhost:3000
```

## API

```bash
# List active faults + all scenarios with config schemas
curl -s $BASE/__demo/faults -H "$AUTH" | jq

# Activate a fault
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"<fault>","config":{...},"ttlSeconds":300}' | jq

# Deactivate one fault
curl -s -X DELETE $BASE/__demo/faults/<name> -H "$AUTH"

# Reset all faults
curl -s -X POST $BASE/__demo/faults/reset -H "$AUTH"
```

- `ttlSeconds` (1–3600, optional) auto-expires the fault — safe for demos.
- Re-activating a fault replaces its config.
- Every activation/deactivation/expiry is logged (`fault activated`, `fault deactivated`, `fault expired`) — OpsPilot can audit them in Loki.
- `shoppulse_faults_active` gauge reflects the count.

## Faults

| Name | Config | Effect |
|---|---|---|
| `apiFailure` | `routes?: string[]`, `statusCode?: number` (default 500) | Matched endpoints return the status immediately. `routes` omitted → all API routes. Patterns support `:param` (e.g. `/api/orders/:id`). `/__demo`, `/metrics`, health are never faulted. |
| `apiLatency` | `routes?: string[]`, `delayMs?: number` (clamped 500–10000) | Matched endpoints sleep before handling. |
| `dbUnavailable` | — | Every Prisma query throws P1001-style error → API 500s, `/health/ready` → 503. |
| `slowQuery` | `delayMsPerQuery?: number` (clamped to `FAULT_MAX_DB_DELAY_MS`, default 2000) | Every DB query delayed; `shoppulse_db_query_duration_seconds` p95/p99 climb. |
| `poolSaturation` | `maxConcurrent?: number` (1–10, default 2) | In-app semaphore lets only N queries run; others wait — `shoppulse_db_pool_waiting_queries` rises, latency climbs, **without** exhausting real Postgres connections. |
| `paymentFailure` | `mode?: "unavailable" \| "error500" \| "timeout"` | `POST /api/orders` fails: order → FAILED (HTTP 402), `shoppulse_payment_failures_total` increments. `timeout` waits 8s first. |
| `deploymentRegression` | — | Enables buggy-release path: illegal `PENDING → SHIPPED` transition allowed (admin status PATCH). Inspect via `shoppulse_app_info` + OrderEvent notes. |
| `jobFailure` | `jobTypes?: string[]`, `failRate?: number` (0–1), `delayMs?: number` | Background jobs fail randomly/retry with backoff, or run delayed. `shoppulse_job_failures_total`, `shoppulse_jobs_processed_total{result="failure"}`. |

## Non-API scenarios

- **containerFailure** — `docker compose stop api` / `docker compose start api` (operator action; see docker-setup.md).
- **resourceSpike** — `docker compose --profile stress up -d stress`, then bounded `stress-ng` inside; hard limits 0.5 CPU / 128MB.

## Safety properties

- No shell or SQL execution through the fault API.
- All parameters are whitelisted/clamped; unknown fault names → 400.
- Fault state is in-memory and per-process; `reset` returns the system to healthy.
