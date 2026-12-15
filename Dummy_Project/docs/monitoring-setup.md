# Monitoring Setup

## Data flow

```
ShopPulse API ──stdout JSON──▶ Docker logs ──▶ Alloy ──▶ Loki ──▶ Grafana
ShopPulse API ──/metrics─────▶ Prometheus ──▶ Grafana
postgres-exporter ───────────▶ Prometheus ──▶ Grafana
cAdvisor ────────────────────▶ Prometheus ──▶ Grafana
```

## Prometheus (`monitoring/prometheus/prometheus.yml`)

Scrape jobs: `shoppulse-api` (`api:3000/metrics`), `postgres` (postgres-exporter), `cadvisor`, `prometheus` self. 15s interval, 7d retention.

Key app metrics (all prefixed `shoppulse_`):

- `shoppulse_http_requests_total{method,route,status}`
- `shoppulse_http_request_duration_seconds{method,route}` (histogram)
- `shoppulse_http_errors_total{route}`
- `shoppulse_db_query_duration_seconds{operation}` (histogram)
- `shoppulse_db_queries_total{result}`, `shoppulse_db_pool_waiting_queries`
- `shoppulse_jobs_processed_total{job_type,result}`, `shoppulse_job_failures_total{job_type}`, `shoppulse_job_duration_seconds`, `shoppulse_job_last_success_timestamp_seconds`
- `shoppulse_payment_requests_total{result}`, `shoppulse_payment_failures_total`, `shoppulse_payment_duration_seconds`
- `shoppulse_faults_active`, `shoppulse_app_info{version,build_id,git_sha}`
- `shoppulse_process_*` / `shoppulse_nodejs_*` (default process metrics)

## Grafana

Provisioned automatically at startup (`monitoring/grafana/provisioning`):

- Datasources: `Prometheus` (default), `Loki`
- Dashboards folder **ShopPulse**:
  - *ShopPulse - API & Application*: request rate, error rate, latency p50/p95/p99, DB query duration, jobs, payments, active faults, live Loki logs
  - *ShopPulse - Infrastructure*: per-container CPU/memory/restarts (cAdvisor), Postgres connections/transactions/DB size (postgres-exporter)

Login: `admin` / `admin` (override via `GRAFANA_ADMIN_USER`/`GRAFANA_ADMIN_PASSWORD`).

## Loki + Alloy

- `monitoring/loki/loki-config.yaml` — single-binary filesystem TSDB store, 7d retention.
- `monitoring/alloy/config.alloy` — discovers `shoppulse-*` containers via the Docker socket, tails logs, parses the app's JSON fields (`level`, `timestamp`, `requestId`, `endpoint`, `status`) into Loki labels/fields, forwards to `loki:3100`.

Query example in Grafana (Explore → Loki):

```logql
{container="shoppulse-api"} |= "error"
{container="shoppulse-api"} | json | level="error"
```

## cAdvisor

Raw metrics at `http://localhost:8085/metrics`; Prometheus scrapes `container_cpu_usage_seconds_total`, `container_memory_working_set_bytes`, `container_start_time_seconds` for `name=~"shoppulse-.*"`.

## PostgreSQL Exporter

Connects to `db:5432` via `DATA_SOURCE_NAME`; exposes `pg_stat_database_*`, `pg_database_size_bytes`, locks, etc.

## Structured logging contract

Every app log line is JSON on stdout:

```json
{"timestamp":"...","level":"info","service":"shoppulse-api","message":"GET /api/products -> 200 (12ms)","requestId":"...","method":"GET","endpoint":"/api/products","status":200,"durationMs":12}
```

No passwords, tokens, or card data are ever logged.
