# Docker Setup

## Services (`docker-compose.yml`)

| Container | Image / build | Ports | Purpose |
|---|---|---|---|
| `shoppulse-api` | `build: .` (multi-stage) | 3000 | ShopPulse API + job worker |
| `shoppulse-db` | `postgres:16-alpine` | 5432 | PostgreSQL (named volume `pgdata`) |
| `shoppulse-payment` | `build: ./mock-payment-service` | — | Mock payment service |
| `shoppulse-prometheus` | `prom/prometheus:v2.53.0` | 9090 | Metrics scrape/TSDB |
| `shoppulse-grafana` | `grafana/grafana:11.2.0` | 3001→3000 | Dashboards (admin/admin default) |
| `shoppulse-loki` | `grafana/loki:3.2.0` | 3100 | Log store |
| `shoppulse-alloy` | `grafana/alloy:v1.4.1` | 12345 | Docker log collector → Loki |
| `shoppulse-cadvisor` | `gcr.io/cadvisor/cadvisor:v0.49.1` | 8085 | Container CPU/mem metrics |
| `shoppulse-postgres-exporter` | `prometheuscommunity/postgres-exporter:v0.15.0` | — | Postgres metrics |
| `shoppulse-stress` | `alpine:3.20` (profile `stress`) | — | Optional bounded stress container |

## Commands

```bash
docker compose up -d --build     # build + start everything
docker compose up -d db          # just postgres (for local dev)
docker compose logs -f api       # follow API logs (JSON)
docker compose ps                # status + health
docker compose down              # stop (keeps volumes)
docker compose down -v           # stop + wipe volumes (fresh DB)
```

## API container startup

`CMD` runs `prisma migrate deploy` → `tsx prisma/seed.ts` → `node dist/server.js`. Migrations are idempotent; the seed uses `upsert` so restarts are safe.

## Health checks & restart policy

- `api`, `db`, `payment` have `healthcheck` + `restart: unless-stopped`.
- Compose `depends_on` with `condition: service_healthy` for `db` → `api`, `db` → `postgres-exporter`.
- Resource limits (`deploy.resources.limits`) on app/db/payment/stress; monitoring containers are intentionally unlimited for the demo but isolated on the `shoppulse` bridge network.

## Scenario 7 — container failure (manual, by design)

The app/AI must not control the Docker daemon, so container faults are triggered by an operator:

```bash
docker compose stop api      # API down → /health/ready fails upstream, Alloy logs stop
docker compose start api     # recovery
```

Evidence: cAdvisor/Prometheus `up{job="shoppulse-api"} == 0`, container restart metrics, Loki log gap.

## Scenario 8 — resource spike (bounded)

```bash
docker compose --profile stress up -d stress
docker exec shoppulse-stress sh -c 'apk add stress-ng && stress-ng --cpu 1 --timeout 30s'
docker compose --profile stress stop stress   # auto-terminates workload
```

Limits: `cpus: 0.5`, `memory: 128M`. The container sleeps indefinitely until stopped — no runaway workload.

## Scenario 9 — deployment regression (versioning)

Build/record version metadata via env:

```bash
GIT_SHA=$(git rev-parse HEAD) BUILD_ID=ci-123 APP_VERSION=1.1.0 \
  docker compose up -d --build api
```

Surfaced at `/health/live`, `/api/health`, and the `shoppulse_app_info{version,build_id,git_sha}` metric. The `deploymentRegression` fault then enables the buggy code path (illegal order transition) to simulate a bad release.

## Network isolation

All services share only the `shoppulse` bridge network. Monitoring ports are bound to localhost-friendly defaults; change port mappings if they collide with existing infrastructure.
