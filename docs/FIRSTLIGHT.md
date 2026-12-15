# FirstLight (OpsPilot) — Platform Documentation

FirstLight is a multi-tenant DevOps observability and **AI-assisted incident investigation** platform. It investigates external systems **read-only** — it never writes to, restarts, or modifies any observed system.

**ShopPulse is NOT FirstLight.** ShopPulse (`Dummy_Project/`) is the monitored demo e-commerce application. FirstLight investigates it (and any other project) through read-only integrations: Prometheus, Loki, an application health API, and GitHub.

---

## 1. Architecture

```
┌────────────────────┐   JWT    ┌──────────────────────────────────────────┐
│  Next.js frontend  │─────────▶│  FastAPI backend (:8000)                  │
│  (localhost:3002)  │          │  ├── REST API  auth/projects/               │
└────────────────────┘          │  │           investigations/connectors     │
                               │  ├── MCP server /mcp/  (read-only tools)    │
                               │  ├── LangGraph investigation engine         │
                               │  └── async worker (embedded, job queue)     │
                               │         │                                   │
                               │         ▼ per-project connectors            │
                               │   Prometheus · Loki · App health · GitHub   │
                               └──────────────────────────────────────────┘
                                        │
                                        ▼
                            Supabase Postgres (users, projects,
                            integrations, investigations, reports,
                            evidence — Alembic migrations)
```

**Monitored target (ShopPulse compose stack):** API (:3000) · mock payment (:4000) · Prometheus (:9090) · Loki (:3100) · Grafana (:3001) · cAdvisor · Alloy log shipper.

---

## 2. Core concepts

### Users & auth

- Email/password register + login → JWT bearer token (client-side storage).
- `is_admin` flag (from `ADMIN_EMAILS`, default `jahnvi.mechlin11@gmail.com`) gates the **legacy env-global ShopPulse target**: `/api/v1/metrics`, `/logs`, `/shoppulse`, `/github` and project-less investigations. Everyone else must use project-scoped paths.

### Projects (unit of isolation)

- A project = name + environment + up to 4 integrations: **Prometheus, Loki, App Health, GitHub**.
- Credentials are **Fernet-encrypted at rest**, write-only via the API (never returned).
- `PUT /integrations/{type}` auto-probes the saved config and stores real `connection_status`; `POST .../test` re-checks.
- `POST /{id}/detect-metrics` reads the project's Prometheus catalog and auto-generates capability→PromQL mappings (the wizard's **Auto-detect** button).
- `GET /{id}/metrics/query-range` serves project-scoped PromQL range queries for dashboard charts.
- All project/investigation endpoints enforce ownership — cross-user access returns 404.

### Project profiles (backend-only)

- `generic` — default for every user-created project. Universal probes (`up`, series count, Loki error scans, health ping, commits) + whatever capability mappings exist.
- `shoppulse` — reserved for seeded/special projects; adds built-in ShopPulse mappings and ShopPulse-only tools (fault catalog, build info). **Not selectable in the UI.**

### Metric capabilities

The engine reasons in terms of 12 standard capabilities, each mapped to PromQL per project:

`http_request_rate` `http_error_rate` `http_request_latency` `database_query_duration` `database_connection_pressure` `cpu_utilization` `memory_utilization` `network_activity` `background_job_failures` `background_job_duration` `payment_request_rate` `payment_failure_rate`

Mappings live in `projects.context.metrics.mappings`; explicit user mappings override detected ones. Unmapped capabilities are **omitted, never fake-zero**.

### Investigation engine

LangGraph pipeline (`src/agent/`):

`initialize → classify → plan → collect_{metrics,logs,app_health,deploy} → correlate → evaluate → root_cause → recommendations → finalize`

- Bounded loops: max 2 re-planning iterations, 40 tool calls, per-call timeouts, query cache.
- **Hybrid hypotheses**: 27 deterministic templates gated by `required_sources`/`required_capabilities`; optional LLM suggestions (schema-validated, deduped, capped) that cannot declare support.
- **Deterministic evaluation**: rule functions (`_signals_*`) score hypotheses — capability signals first, `shoppulse_*` names as fallback. LLM may narrate/promote only with valid evidence citations; deterministic confidence is authoritative.
- **Standard evidence model**: every item carries `evidence_type`, `capability`, `observation`, `collection_status` (`success|empty|error`), `project_id`. Empty ≠ healthy.
- `LLM_ENABLED=false` → fully deterministic engine (Gemini provider optional).

Reports persist to `investigation_reports` + `investigation_evidence` with full citation auditability.

---

## 3. API overview (`/api/v1`)

| Group | Routes | Access |
|---|---|---|
| Auth | `register`, `login`, `me` | public / user |
| Projects | CRUD, `integrations/{type}` PUT/test, `detect-metrics`, `metrics/query-range`, `status` | owner |
| Investigations | create (202 queued), list, detail, status | owner / admin for project-less |
| Metrics/Logs/ShopPulse/GitHub | legacy env-global connector routes | **admin only** |
| MCP | `/mcp/` Streamable HTTP — read-only tool surface | context-scoped |

Error envelope: `{"error": {"code", "message"}}`.

---

## 4. Frontend pages

| Route | Purpose |
|---|---|
| `/`, `/login`, `/register` | Landing + JWT auth |
| `/dashboard` | Overview — engine health, project integrations, metric charts (classic 4 when the project's Prometheus exposes ShopPulse metrics, else per-capability charts), recent investigations |
| `/projects`, `/projects/new` | Project CRUD + integration wizard (auto-detect, test connection) |
| `/incidents` | Project-scoped investigation list |
| `/investigations/new` | Incident form — type, description, severity, window; locked to selected project |
| `/investigations/[id]` | Full report — root cause, confidence, symptoms, citations, timeline, evidence |
| `/infrastructure` | Selected project's integration statuses |
| `/settings` | Project summary + connection info + safety model |

Light/dark theme; all pages show explicit empty states when no project is selected.

---

## 5. Configuration

**Backend** (`backend/.env`, see `.env.example`): `DATABASE_URL` (Supabase — the only DB), `JWT_SECRET`, `ENCRYPTION_KEY`, `ADMIN_EMAILS`, `FRONTEND_ORIGINS`, optional `LLM_ENABLED`/`GEMINI_API_KEY`, legacy `PROMETHEUS_URL`/`LOKI_URL`/`SHOPPULSE_*`/`GITHUB_*`.

**Frontend** (`frontend/.env.local`): `NEXT_PUBLIC_API_URL` — **build-time** baked.

**ShopPulse** (`Dummy_Project/.env`): `DATABASE_URL` (its own Supabase project), `AUTH_SECRET`, `DEMO_ADMIN_TOKEN`, `PAYMENT_SERVICE_URL` (`http://payment:4000` inside compose — never `localhost` in containers).

---

## 6. Run locally

```powershell
# ShopPulse stack (Docker)
cd Dummy_Project; docker compose up -d

# FirstLight backend
cd backend; .\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn src.main:app --port 8000

# FirstLight frontend
cd frontend; npm run dev    # :3002
```

Ports: backend 8000 · frontend 3002 · ShopPulse API 3000 · payment 4000 · Prometheus 9090 · Loki 3100 · Grafana 3001 · cAdvisor 8085.

Tests: `cd backend; pytest` (~296 tests, all HTTP mocked).

---

## 7. Deployment (one VPS)

Root `docker-compose.prod.yml` runs everything: ShopPulse api+payment, Prometheus/Grafana/Loki/Alloy/cAdvisor, FirstLight backend (migrations on start) + frontend. Only frontend (:3002) and backend (:8000) are public; Prometheus/Loki stay internal. Secrets live in the server `.env` — never in GitHub. CI: `.github/workflows/deploy.yml` (SSH deploy on push to main; secrets `VPS_HOST/USER/SSH_KEY/PORT`). Full runbook: `deploy/VPS-SETUP.md`.

---

## 8. Security model

- Read-only integrations only — no write/remediation tools exist anywhere.
- Per-project connector scoping via signed context JWT; MCP middleware resolves connectors from context, not globals.
- Admin gating for the legacy global target; ownership enforced on every project/investigation path.
- Evidence treated as untrusted data — never becomes tool arguments (prompt-injection defense).
- Deterministic confidence is authoritative; LLM output is advisory and citation-validated.
- `NODE_ENV=production` disables ShopPulse fault endpoints; demo deployments keep faults enabled deliberately.

---

## 9. Known limitations

- Legacy global dashboard charts exist only for the admin ShopPulse target; other projects get project-scoped classic/capability charts instead.
- Evaluation scoring is Prometheus-centric — Loki/GitHub evidence is collected and cited but weighted lightly.
- LLM mode requires `GEMINI_API_KEY`; deterministic mode is the default and fully functional.
- `docs/agent_architecture.md` has the deep engine reference; `backend/docs/investigation_evaluation.md` has the eval framework + results.
