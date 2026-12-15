# ShopPulse API Documentation

Base URL: `http://localhost:3000`

Interactive Swagger UI: **http://localhost:3000/api/docs/** (spec at `/api/docs/openapi.yaml`)

All responses use a consistent envelope:

```json
{ "data": { } }
```

Errors:

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "...", "details": [] } }
```

Auth: `Authorization: Bearer <token>` (obtained from `/api/users/login` or `/register`). Admin-only endpoints require the seeded admin account.

---

## Health & observability

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/health/live` | none | Liveness — always 200 while process runs. Includes version/build/git SHA. |
| GET | `/health/ready` | none | Readiness — checks DB connectivity; 503 when DB down. |
| GET | `/api/health` | none | Combined health + DB check. |
| GET | `/metrics` | none | Prometheus exposition format. |

## Users

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/users/register` | none | `{email, name, password}` → `{user, token}` |
| POST | `/api/users/login` | none | `{email, password}` → `{user, token}` |
| GET | `/api/users` | Bearer | Paginated list. Query: `page`, `pageSize`, `search` |
| GET | `/api/users/:id` | Bearer | User detail (no password hash) |

## Products

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/products` | optional | List/search. Query: `page`, `pageSize`, `category`, `search`, `active` |
| GET | `/api/products/:id` | optional | Product detail incl. inventory |
| POST | `/api/products` | Bearer | `{sku, name, description?, priceCents, category, quantity}` |
| PATCH | `/api/products/:id` | Bearer | Update name/description/priceCents/category/active |
| PATCH | `/api/products/:id/inventory` | Bearer | `{quantity}` absolute or `{delta}` relative |

## Orders

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/orders` | Bearer | `{items:[{productId,quantity}], cardToken?}` — creates PENDING order, charges payment, enqueues fulfillment |
| GET | `/api/orders` | optional | Non-admin sees own orders only. Query: `page`, `pageSize`, `status`, `userId` (admin) |
| GET | `/api/orders/:id` | Bearer | Order + items + full `events` history. Owner or admin only |
| PATCH | `/api/orders/:id/status` | admin | `{status, note?}` — validated transitions |
| POST | `/api/orders/:id/cancel` | Bearer | Cancels PENDING/PAID/FULFILLING, restocks |

## Payments

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/payments` | Bearer | `{amountCents, currency?, description?, orderId?, cardToken?}` — standalone charge via mock payment service. 201 CAPTURED / 402 FAILED (recorded) |
| GET | `/api/payments` | optional | Paginated list; non-admin sees own. Query: `page`, `pageSize`, `status` |
| GET | `/api/payments/:id` | Bearer | Payment record + live `providerStatus` from mock service. Owner or admin |

## Background jobs

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/jobs` | admin | Job queue status. Query: `status`, `type`, `page`, `pageSize`. Returns jobs + per-status summary counts |

Order statuses: `PENDING → PAID → FULFILLING → SHIPPED → DELIVERED`, plus `CANCELLED`, `FAILED`.

Payment failure returns HTTP **402** with `{orderId, orderNumber}` details and the order marked `FAILED`.

## Fault simulation (demo only)

Router is mounted at `/__demo/faults`, requires `Authorization: Bearer $DEMO_ADMIN_TOKEN`, returns **404 when `NODE_ENV=production`**.

| Method | Path | Description |
|---|---|---|
| GET | `/__demo/faults` | List active faults + available scenarios + config schemas |
| POST | `/__demo/faults` | Activate: `{name, config?, ttlSeconds?}` |
| DELETE | `/__demo/faults/:name` | Deactivate one fault |
| POST | `/__demo/faults/reset` | Clear all faults |

See [fault-simulation-guide.md](fault-simulation-guide.md).

## Mock payment service (`:4000`)

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness |
| POST | `/charge` | `{orderNumber, amountCents, currency?, cardToken?}` → `{paymentRef, status:"captured"}` |
| POST | `/__demo/fail` | `{enabled, mode}` — `error500` / `timeout` / `unavailable` (socket destroy) |
| GET | `/__demo/fail` | Current fail mode |
| POST | `/charge` | `{orderNumber, amountCents, currency?, cardToken?}` → payment record `{paymentRef, status:"captured"}` |
| GET | `/payments/:ref` | Payment status lookup → `{paymentRef, status, amountCents, ...}` |
| GET | `/payments` | Last 50 payment records |
