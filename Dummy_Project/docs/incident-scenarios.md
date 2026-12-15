# Incident Scenarios

Ten deliberately triggerable failure modes for OpsPilot AI to detect, investigate, and remediate. For each: how to trigger, what evidence appears, how to reset.

Prereqs: stack running (`docker compose up -d`), `AUTH="authorization: Bearer demo-admin-token"`, `BASE=http://localhost:3000`.

---

## 1. API Failure (HTTP 500s on selected endpoints)

**Trigger**
```bash
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"apiFailure","config":{"routes":["/api/orders","/api/products/:id"]},"ttlSeconds":300}'
curl -s $BASE/api/products            # → 500 SIMULATED_FAILURE
curl -s $BASE/api/orders              # → 500
```

**Evidence**
- `shoppulse_http_errors_total{route=...}` and `shoppulse_http_requests_total{status="500"}` climb.
- Logs: `api failure fault triggered` (warn) + request log with `status:500`, `requestId`.
- `shoppulse_faults_active = 1`.

**Reset**: `POST /__demo/faults/reset` or `DELETE /__demo/faults/apiFailure`, or wait for TTL.

## 2. API Latency (5–10s artificial delays)

**Trigger**
```bash
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"apiLatency","config":{"routes":["/api/products"],"delayMs":8000},"ttlSeconds":300}'
time curl -s $BASE/api/products        # ~8s
```

**Evidence**
- `shoppulse_http_request_duration_seconds` p95/p99 for `/api/products` jumps into the 5–10s buckets.
- Log: `api latency fault triggered` with `delayMs`.
- Node event-loop stays healthy (unlike a real CPU spin) — good contrast case.

**Reset**: reset endpoint or TTL expiry.

## 3. Database Unavailability

Two levels:

```bash
# App-level (fault API):
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"dbUnavailable"}'
curl -s $BASE/api/products            # → 500 (Prisma error)
curl -s $BASE/health/ready            # → 503 not_ready

# Real container stop (full outage):
docker compose stop db
curl -s $BASE/health/ready            # → 503
```

**Evidence**
- `shoppulse_db_queries_total{result="error"}` spikes; API 5xx rate up.
- `/health/ready` → 503; postgres-exporter `pg_up`/`up` metrics drop; cAdvisor shows db container stopped.
- Logs: Prisma connection errors + `job worker tick failed` warns.

**Reset**: `POST /__demo/faults/reset` and/or `docker compose start db`.

## 4. Slow Database Query

**Trigger**
```bash
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"slowQuery","config":{"delayMsPerQuery":1500},"ttlSeconds":300}'
for i in 1 2 3; do curl -s $BASE/api/products -o /dev/null; done   # each ~1.5s+ slower
```

**Evidence**
- `shoppulse_db_query_duration_seconds` histogram shifts right (bounded by `FAULT_MAX_DB_DELAY_MS`).
- End-to-end `shoppulse_http_request_duration_seconds` rises proportionally.
- Logs still succeed — isolates DB latency from app errors.

**Reset**: reset endpoint/TTL.

## 5. Database Connection Pool Saturation (bounded)

**Trigger**
```bash
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"poolSaturation","config":{"maxConcurrent":2},"ttlSeconds":300}'
# generate concurrent load
for i in $(seq 1 10); do curl -s $BASE/api/products -o /dev/null & done; wait
```

**Evidence**
- `shoppulse_db_pool_waiting_queries` > 0 while load runs.
- `shoppulse_db_query_duration_seconds` includes gate wait time → latency climbs, throughput throttles.
- **Postgres itself stays healthy** — `pg_stat_database_numbackends` does NOT spike (bounded in-app gate, unlike a real pool exhaustion).

**Reset**: reset endpoint/TTL.

## 6. Payment Service Failure

**Trigger**
```bash
# get a product id, then with a user token:
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"paymentFailure","config":{"mode":"unavailable"}}'
curl -s -X POST $BASE/api/orders -H "authorization: Bearer $USER_TOKEN" \
  -H 'content-type: application/json' -d '{"items":[{"productId":"<PID>","quantity":1}]}'
# → HTTP 402, order status FAILED
```

Alternative (service-side chaos): `curl -X POST http://localhost:4000/__demo/fail -d '{"enabled":true,"mode":"error500"}'` — note the payment container port isn't published by default; exec inside or add a port mapping if needed.

**Modes**: `unavailable` (client-side simulated outage), `error500`, `timeout` (8s delay then fail).

**Evidence**
- `shoppulse_payment_requests_total{result="failure"}`, `shoppulse_payment_failures_total` ↑, `shoppulse_payment_duration_seconds` for timeout mode.
- Order lands `FAILED` with `failureReason`; OrderEvent records it; inventory reservations released (stock unchanged).
- Log: `payment service call failed` / `order payment failed` with orderNumber.

**Reset**: `POST /__demo/faults/reset` (app-side) or `POST :4000/__demo/fail {"enabled":false}` (service-side).

## 7. Container Failure

```bash
docker compose stop api       # or: docker compose stop payment / db
docker compose start api
```

**Evidence**
- Prometheus `up{job="shoppulse-api"}` → 0; target health "down" in Prometheus UI.
- cAdvisor series for `shoppulse-api` stop; `container_start_time_seconds` changes on restart.
- Loki: log stream gap, then `shoppulse api listening` on recovery.
- If `db` stopped: `/health/ready` 503 (see scenario 3).

**Reset**: `docker compose start <service>`.

## 8. Resource Spike (bounded)

```bash
docker compose --profile stress up -d stress
docker exec shoppulse-stress sh -c 'apk add --no-cache stress-ng >/dev/null && stress-ng --cpu 1 --timeout 20s'
docker stats shoppulse-stress --no-stream
docker compose --profile stress stop stress
```

**Evidence**
- cAdvisor/Prometheus: `container_cpu_usage_seconds_total` rate ≈ 0.5 CPU (the limit), memory ≤128MB.
- API latency may rise slightly (shared host CPU) — realistic noisy-neighbor signal.
- Hard caps guarantee termination; no unbounded load.

**Reset**: `docker compose --profile stress stop stress` (workload self-terminates after `--timeout`).

## 9. Deployment Regression

Simulates shipping a buggy build.

```bash
# 1) deploy "bad" version with metadata
GIT_SHA=deadbeef BUILD_ID=bad-42 APP_VERSION=1.1.0-rc.1 \
  docker compose up -d --build api

# 2) enable regression behavior
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"deploymentRegression"}'

# 3) observe: admin can now illegally jump PENDING -> SHIPPED
curl -s -X PATCH $BASE/api/orders/<PENDING_ORDER_ID>/status \
  -H "authorization: Bearer $ADMIN_TOKEN" -H 'content-type: application/json' \
  -d '{"status":"SHIPPED"}'   # succeeds ONLY under regression
```

**Evidence**
- `shoppulse_app_info{version="1.1.0-rc.1",build_id="bad-42",git_sha="deadbeef"}` changes — OpsPilot's GitHub MCP can correlate with the commit/PR.
- OrderEvent note `(regression build) skipped fulfillment`; order skips FULFILLING.
- Normal builds reject the transition with 409.

**Reset**: `POST /__demo/faults/reset`, redeploy previous image.

## 10. Background Job Failure

**Trigger**
```bash
curl -s -X POST $BASE/__demo/faults -H "$AUTH" -H 'content-type: application/json' \
  -d '{"name":"jobFailure","config":{"jobTypes":["order_fulfillment"],"failRate":1,"delayMs":0},"ttlSeconds":300}'
# place an order → fulfillment job retries 3x then FAILED; order stuck at PAID
```

Variants: `failRate:0.5` (flaky), `delayMs:10000` (slow jobs, orders stay PAID longer).

**Evidence**
- `shoppulse_job_failures_total{job_type="order_fulfillment"}` ↑; `shoppulse_jobs_processed_total{result="failure"}` ↑.
- `shoppulse_job_duration_seconds{result="failure"}`; `shoppulse_job_last_success_timestamp_seconds` stalls.
- `BackgroundJob` rows: `status=FAILED`, `attempts=3`, `lastError="Simulated job failure..."`.
- Orders remain `PAID` (not SHIPPED) — fulfillment backlog visible.
- Logs: `background job failed` errors with jobId/type/attempts.

**Reset**: `POST /__demo/faults/reset`, then re-enqueue or let retries succeed on next orders.

---

## Quick reference — observe → reset loop

```bash
# observe
curl -s $BASE/__demo/faults -H "$AUTH" | jq .data.active
curl -s $BASE/metrics | grep shoppulse_
curl -s 'http://localhost:3100/loki/api/v1/query_range?query={container="shoppulse-api"}&limit=20' | jq

# reset
curl -s -X POST $BASE/__demo/faults/reset -H "$AUTH"
docker compose start api db   # if containers were stopped
```
