# ShopPulse

> Project lives in `Dummy_Project/` inside the `FirstLight` workspace. All commands below run from that directory.

A realistic, containerized demo e-commerce and order-management backend built as the **target system for OpsPilot AI** — an agentic DevOps observability and incident-investigation platform.

ShopPulse is intentionally small and modular, but it ships with:

- A working REST API (users, products, orders, payments)
- PostgreSQL + Prisma data layer
- Prometheus metrics, Grafana dashboards, Loki log aggregation (Alloy collector)
- cAdvisor container metrics and PostgreSQL Exporter
- A **controlled fault-simulation system** covering 10 incident scenarios
- Structured JSON logging with request IDs for traceability

## Quick start (Docker — recommended)

```bash
cp .env.example .env        # optional; sane defaults are built in
docker compose up -d --build
```

Wait ~30s for migrations + seed, then:

| Service        | URL                        |
|----------------|----------------------------|
| ShopPulse API  | http://localhost:3000      |
| Swagger UI     | http://localhost:3000/api/docs/ |
| Grafana        | http://localhost:3001      |
| Prometheus     | http://localhost:9090      |
| Loki API       | http://localhost:3100      |
| cAdvisor       | http://localhost:8085      |
| Mock payments  | http://localhost:4000      |

Demo credentials (seeded):

- `admin@shoppulse.demo` / `admin-password` (admin role)
- `customer@shoppulse.demo` / `customer-password`

Try it:

```bash
# login
TOKEN=$(curl -s -X POST http://localhost:3000/api/users/login \
  -H 'content-type: application/json' \
  -d '{"email":"admin@shoppulse.demo","password":"admin-password"}' | jq -r .data.token)

# list products
curl -s http://localhost:3000/api/products | jq

# create an order (auto-pays via mock payment service, auto-fulfills via job worker)
PID=$(curl -s 'http://localhost:3000/api/products?pageSize=1' | jq -r '.data.data[0].id')
curl -s -X POST http://localhost:3000/api/orders \
  -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d "{\"items\":[{\"productId\":\"$PID\",\"quantity\":1}]}" | jq
```

## Fault simulation (the fun part)

Fault endpoints live under `/__demo/faults`, require `Authorization: Bearer $DEMO_ADMIN_TOKEN` (default `demo-admin-token`), and are **disabled entirely when `NODE_ENV=production`**.

```bash
# list scenarios + active faults
curl -s http://localhost:3000/__demo/faults -H "authorization: Bearer demo-admin-token" | jq

# inject 500s on /api/products for 2 minutes
curl -s -X POST http://localhost:3000/__demo/faults \
  -H "authorization: Bearer demo-admin-token" -H 'content-type: application/json' \
  -d '{"name":"apiFailure","config":{"routes":["/api/products"]},"ttlSeconds":120}' | jq

# reset everything
curl -s -X POST http://localhost:3000/__demo/faults/reset \
  -H "authorization: Bearer demo-admin-token"
```

Full per-scenario guide: **[docs/fault-simulation-guide.md](docs/fault-simulation-guide.md)** and **[docs/incident-scenarios.md](docs/incident-scenarios.md)**.

## Local development (no Docker)

```bash
npm install
cp .env.example .env
# DATABASE_URL must point at Supabase (see .env.example) - no local postgres
npx prisma migrate deploy
npm run seed
npm run dev          # API on :3000
node mock-payment-service/server.js   # payments on :4000
```

## Testing

```bash
npm test                                   # unit tests (no DB needed)
RUN_INTEGRATION=1 APP_BASE_URL=http://localhost:3000 npm test   # against live stack
```

## Documentation

- [docs/architecture.md](docs/architecture.md) — system design
- [docs/api-documentation.md](docs/api-documentation.md) — REST API reference
- [docs/docker-setup.md](docs/docker-setup.md) — containers, compose, resource limits
- [docs/monitoring-setup.md](docs/monitoring-setup.md) — Prometheus/Grafana/Loki/Alloy/cAdvisor/postgres-exporter
- [docs/fault-simulation-guide.md](docs/fault-simulation-guide.md) — fault API reference
- [docs/incident-scenarios.md](docs/incident-scenarios.md) — how to trigger/observe/reset each of the 10 scenarios

## OpsPilot integration notes

- Metrics: `GET /metrics` (Prometheus format) — scraped by Prometheus, visible in Grafana.
- Logs: JSON on stdout → collected by Grafana Alloy → Loki. Fields: `timestamp`, `level`, `service`, `message`, `requestId`, `method`, `endpoint`, `status`, `durationMs`.
- Git metadata: `APP_VERSION`, `BUILD_ID`, `GIT_SHA` env vars → exposed via `/health/live`, `/api/health`, and `shoppulse_app_info` metric.
- Faults are in-memory, auditable via logs (`fault activated` / `fault deactivated` / `fault expired`), and auto-expire via `ttlSeconds`.
