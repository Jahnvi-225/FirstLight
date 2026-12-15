# FirstLight — AI-Assisted DevOps Incident Investigation Platform

> Case study documentation. FirstLight is a configurable, multi-tenant observability and incident-investigation platform that works with **any** application exposing standard monitoring endpoints — it is not tied to any single stack or demo target.

---

## 1. Project Overview

| Field | Detail |
|---|---|
| **Project name** | FirstLight (backend codename: OpsPilot) |
| **Description** | A web platform that autonomously investigates production incidents by collecting evidence from a project's own monitoring stack (metrics, logs, health endpoints, deployment history) and producing cited root-cause reports. |
| **Category** | AI-powered SaaS / DevOps tooling / Web application |
| **Industry / domain** | Site Reliability Engineering (SRE), DevOps, incident management |
| **Duration** | ~2 weeks of intensive development (design → working platform with tests, CI, deployment packaging) |
| **Status** | Deployed-ready — containerized production stack, CI pipeline, documented runbook |
| **Target users** | SREs, backend engineers, on-call engineers, DevOps teams managing multiple services |
| **Repository** | https://github.com/Jahnvi-225/FirstLight |

---

## 2. Problem Statement

**What problem are we solving?**

When a production incident occurs, engineers must manually correlate metrics, logs, health checks, and recent deployments across multiple tools — often under time pressure. Root-cause analysis is slow, inconsistent, and depends heavily on individual experience.

**Why is this important?**

- Mean Time To Resolution (MTTR) directly affects revenue, user trust, and SLA compliance.
- Manual correlation across Prometheus, Loki, health endpoints, and GitHub is error-prone and slow.

**How is it currently handled?**

- Engineers open Grafana, query logs, check deploy history, and form hypotheses manually.
- Existing AIOps tools are either expensive enterprise suites, black boxes with no evidence trail, or require deep per-application configuration.

**Limitations of existing solutions:**

- **No evidence auditability** — most AI tools give an answer without showing *what data* supported it.
- **Per-app hardcoding** — investigation logic is typically written for one specific application.
- **No project isolation** — multi-tenant scenarios leak data across teams.
- **Hallucination risk** — LLMs invent causes; confidence is self-reported, not scored.

**Why a new solution?**

A tool that is **project-configurable** (works with any app's monitoring endpoints), **evidence-first** (every claim cites collected data), **deterministically scored** (confidence is computed, not asserted), and **safe by design** (read-only, isolated per project).

---

## 3. Project Objectives

### Primary objectives

- Accept a project + its monitoring endpoints (Prometheus, Loki, health API, GitHub) and run a structured investigation on demand.
- Collect real evidence only — metrics, logs, health status, deployment changes — with full provenance.
- Test hypotheses deterministically and produce a root-cause report with citations.

### Secondary objectives

- Multi-user, multi-project isolation (each user owns their projects; credentials encrypted at rest).
- Automatic metric discovery so users never hand-write PromQL.
- Optional LLM assistance that cannot override deterministic evaluation.

### Success criteria

- Investigation completes end-to-end against any configured project in < 1 minute.
- Reports cite real evidence IDs; unsupported claims are impossible by construction.
- 100% of backend tests pass; honest "insufficient evidence" abstention when warranted.

### Business / technical goals

- Reduce manual triage effort; make incident investigation repeatable and auditable.
- Prove an LLM can assist engineering workflows **safely** — bounded, citation-validated, never authoritative.

---

## 4. Proposed Solution

**What it is:** FirstLight is a platform where each *project* registers its monitoring integrations once; investigations then run a LangGraph-orchestrated pipeline that plans evidence collection, queries the project's own endpoints through a read-only MCP tool surface, scores hypotheses deterministically, and emits a structured report.

**How it solves the problem:** instead of a human correlating dashboards, the engine does it systematically — every evidence item is stored with its source, query, timestamp, and normalized observation; every hypothesis is scored by explicit rules against that evidence.

**What makes it different:**

| Aspect | Typical AIOps | FirstLight |
|---|---|---|
| Configuration | Per-app custom code | Per-project integration URLs + auto-detected metric mappings |
| Evidence | Hidden / summarized | Full audit trail — every claim cites evidence IDs |
| Confidence | LLM self-assessment | Deterministic rubric, LLM cannot override |
| Safety | Often read+write | Strictly read-only tool surface — no remediation tools exist |
| Multi-tenancy | Rare | Per-user projects, encrypted credentials, ownership-enforced APIs |

**Core workflow:** Register → Create project → Add integrations (Prometheus/Loki/health/GitHub) → Auto-detect metrics → Trigger investigation → Engine collects evidence → Deterministic scoring → Report with root cause, confidence, timeline, recommendations.

---

## 5. Features and Functionalities

### Core features

- **Project management** — CRUD for projects; each holds Prometheus, Loki, App Health, and GitHub integrations with encrypted credentials and live connection testing.
- **Automatic metric discovery** — reads the project's Prometheus metric catalog, classifies names into 12 standard capabilities (HTTP rate/error/latency, DB duration/pool, CPU/memory, network, jobs, payments), and generates the PromQL automatically.
- **Investigations** — pick an incident type (API failure, 5xx, latency, DB issue, payment failure, deployment regression, container/job failure, unknown), describe it, set a time window; engine runs async and produces a report.
- **Evidence model** — every item carries type, capability, observation, collection status (`success`/`empty`/`error`), and project ID; empty results are never treated as healthy.
- **Deterministic hypothesis evaluation** — rule functions score each hypothesis against capability-tagged evidence; LLM (optional) can only narrate or promote with valid citations.
- **Dashboard** — live metric charts (classic 4-chart view or per-capability), project integration status, recent investigations.

### Supporting features

- JWT auth (register/login), admin-gated legacy global target, per-user project ownership (404 on cross-access).
- Async job queue with embedded worker, lease-based execution, retry-safe.
- Investigation history, status polling, full report view with expandable evidence and timeline.
- Light/dark theme, explicit empty states everywhere.

### Admin features

- `ADMIN_EMAILS`-gated access to the legacy env-global connector endpoints.
- Project-less investigations restricted to admins.

### AI-powered features

- Optional Gemini LLM for classification refinement, hypothesis suggestions, evaluation narration, and root-cause phrasing — schema-validated, deduplicated, citation-checked, and never able to change deterministic confidence.
- `LLM_ENABLED=false` → fully deterministic engine with identical correctness guarantees.

### Future enhancements

- Project-scoped log/metric explorers, alert ingestion (Alertmanager/PagerDuty), remediation runbooks (human-approved), multi-region deployments, SSO.

---

## 6. Technology Stack

| Category | Technology | Purpose |
|---|---|---|
| Frontend | Next.js 15, TypeScript, Tailwind, Recharts | Dashboard, project wizard, investigation UI |
| Backend | Python 3.12, FastAPI, Uvicorn | REST API, auth, project/investigation services |
| Agent engine | LangGraph 0.6, custom LLM provider layer | Investigation pipeline orchestration |
| Tool surface | MCP (Model Context Protocol), Streamable HTTP | Read-only, validated access to connectors |
| Database | PostgreSQL via Supabase, SQLAlchemy async, Alembic | Users, projects, integrations, investigations, evidence |
| Secrets | PyJWT, Fernet (cryptography) | Auth tokens, encrypted integration credentials |
| AI/LLM | Gemini API (optional) | Reasoning assistance — never authoritative |
| Integrations | HTTPX async clients | Prometheus, Loki, app health, GitHub APIs |
| Infrastructure | Docker, Docker Compose | Per-service images, one-host production stack |
| CI/CD | GitHub Actions (self-hosted runner) | Secrets → .env → compose deploy on push to main |
| Testing | pytest, pytest-asyncio | 296 backend tests, all HTTP mocked |

**Why these choices:**

- **FastAPI + LangGraph** — async-first, typed contracts, graph-based agent orchestration with explicit state and bounded loops.
- **MCP** — standardized, auditable tool boundary; the LLM/agent can never reach connectors except through validated read-only tools.
- **Supabase Postgres** — managed Postgres, no local DB to operate; Alembic for schema migrations.
- **Next.js** — SSR-capable React with trivial static API-client integration and build-time env injection.
- **Self-hosted runner** — deploys run on the VPS itself; no SSH keys or inbound deploy surface.

**Alternatives considered:** LangChain agents (rejected — heavier abstraction, we only needed graph orchestration); Node backend (rejected — Python ecosystem fits ML/agent tooling); local Postgres (rejected — managed Supabase removes ops burden); Kubernetes (overkill for a single-host demo/production target).

**Limitations:** single-worker embedded queue (fine at demo scale; needs a real broker for high concurrency); Gemini is the only LLM provider (interface is swappable); evaluation scoring is metrics-centric — log/GitHub evidence is collected and cited but weighted lightly.

---

## 7. System Architecture

### High-level

```
┌──────────────┐   JWT    ┌────────────────────────────────────────────┐
│ Next.js UI   │─────────▶│ FastAPI backend                             │
│ (browser)    │          │  ├─ REST: auth / projects / investigations  │
└──────────────┘          │  ├─ MCP server /mcp/  (read-only tools)     │
                          │  ├─ LangGraph investigation engine           │
                          │  └─ async worker (embedded job queue)        │
                          │         │                                    │
                          │         ▼ per-project connectors             │
                          │   Prometheus · Loki · Health API · GitHub    │
                          └────────────────────────────────────────────┘
                                     │
                                     ▼
                          Supabase Postgres
                     (users, projects, integrations[encrypted],
                      investigations, reports, evidence)
```

### Frontend architecture

- Route groups: `(public)` landing/login/register, `(app)` dashboard/projects/incidents/investigations/infrastructure/settings.
- `lib/api.ts` — typed fetch client with JWT injection; `lib/auth.ts`, `lib/project.ts` (selected-project state + change events); `lib/theme.ts`.
- All data from the live backend; unavailable sources render explicit empty states — nothing fabricated.

### Backend architecture

- `api/routes/` — auth, projects (CRUD + integrations + detect-metrics + query-range), investigations, legacy admin-gated connectors, health.
- `agent/` — LangGraph `StateGraph`: initialize → classify → plan → collect (metrics/logs/health/deploy) → correlate → evaluate → root_cause → recommendations → finalize; bounded loops (2 iterations, 40 tool calls).
- `agent/tools/` — MCP executor (budgets, timeouts, query cache) + capability-driven query plans.
- `agent/hypotheses/` — 27 deterministic templates gated by required sources/capabilities.
- `services/` — project config resolver (signed context JWT per run), metric discovery, auth, Fernet encryption, job worker.
- `persistence/` — SQLAlchemy async models + repository + Alembic migrations.

### Database schema (key tables)

- `users` — id, email, password_hash, is_admin
- `projects` — id, user_id, name, environment, profile, context (JSON: architecture/metric mappings/log config)
- `project_integrations` — project_id, type (prometheus/loki/app_health/github), url, encrypted credentials, connection_status, last_tested_at
- `investigations` — id, project_id, type, description, severity, status, window, worker lease, errors
- `investigation_reports` — probable_root_cause, confidence, summary, symptoms, missing_evidence, timeline, recommendations
- `investigation_evidence` — investigation_id, evidence_type, source, capability, observation, collection_status, project_id

### API communication

REST under `/api/v1` with JWT bearer; consistent error envelope `{"error": {"code", "message"}}`; async investigations return `202` + poll status. MCP at `/mcp/` (Streamable HTTP) is the agent's only tool surface.

### Authentication & authorization

JWT access tokens; `is_admin` gates the legacy global target; project ownership enforced on every project/investigation path (404 cross-user); credentials Fernet-encrypted at rest and write-only via API.

### External services

Prometheus (metrics), Loki (logs), arbitrary app health endpoint, GitHub API, Supabase Postgres, optional Gemini API — all reached read-only over HTTPS/HTTP from per-project config.

---

## 8. End-to-End Workflows

### Investigation workflow (user perspective)

1. User logs in → lands on project picker.
2. Creates/selects a project → adds Prometheus/Loki/health/GitHub URLs → clicks **Auto-detect** → capability mappings generated.
3. Dashboard shows live charts from the project's own metrics.
4. User opens **New Investigation** → picks incident type (e.g., "API failure / 500 errors"), writes description, sets severity/window → submits.
5. Backend queues the job (202); embedded worker picks it up.
6. Agent resolves the project's connectors, mints a scoped context token, and plans evidence collection via MCP tools.
7. Metrics queries, log searches, health checks, and commit lookups run against the project's endpoints — each result stored as evidence with provenance.
8. Hypotheses are scored deterministically; report assembled with root cause, confidence, timeline, supporting/contradictory evidence, recommendations, and missing-evidence list.
9. Frontend polls status → renders the full report.

### Project onboarding workflow

Register → Projects → Add Project → wizard steps (details → integrations → review with Auto-detect) → save → integration cards show live-tested connection status.

> **Suggested screenshots:** login page, project picker, project wizard (integrations step), dashboard with charts, investigation form, investigation report (root cause + confidence + evidence), infrastructure page, projects list.

---

## 9. Implementation Details

### Folder structure (simplified)

```
FirstLight/
├── backend/
│   ├── src/
│   │   ├── main.py               # app factory, router registration, worker startup
│   │   ├── api/routes/           # auth, projects, investigations, metrics, logs,
│   │   │                         # shoppulse, github, health
│   │   ├── api/deps.py           # auth dependencies, require_admin
│   │   ├── agent/                # graph, runner, state, nodes/, tools/,
│   │   │                         # hypotheses/, llm/, report.py
│   │   ├── connectors/           # prometheus, loki, shoppulse, github, health
│   │   ├── mcp_server/           # /mcp endpoint + per-project context middleware
│   │   ├── services/             # project_config, metric_discovery, auth,
│   │   │                         # crypto, job queue/worker
│   │   ├── persistence/          # models, repository, db session
│   │   ├── schemas/              # pydantic request/response models
│   │   └── config/settings.py    # env-driven settings
│   ├── alembic/                  # migrations
│   ├── tests/                    # agent/, api/, jobs/, persistence/ (~296 tests)
│   ├── evaluation/               # repeatable investigation-quality framework
│   └── docs/                     # agent_architecture.md, investigation_evaluation.md
├── frontend/
│   └── src/
│       ├── app/(public)/         # landing, login, register
│       ├── app/(app)/            # dashboard, projects, incidents,
│       │                         # investigations, infrastructure, settings
│       ├── components/           # Sidebar, UI primitives
│       └── lib/                  # api client, auth, project state, types, theme
├── docker-compose.prod.yml       # backend + frontend production stack
├── deploy/VPS-SETUP.md           # VPS + self-hosted runner runbook
├── .github/workflows/deploy.yml  # self-hosted runner deploy
└── docs/FIRSTLIGHT.md            # combined platform doc
```

### API endpoints (key groups)

- `POST /api/v1/auth/register|login`, `GET /auth/me`
- `GET|POST /api/v1/projects`, `GET|PUT|DELETE /projects/{id}`
- `PUT /projects/{id}/integrations/{type}`, `POST .../test`, `POST /{id}/detect-metrics`, `GET /{id}/metrics/query-range`, `GET /{id}/status`
- `POST /api/v1/investigations` (202), `GET /investigations`, `GET /investigations/{id}`, `GET .../status`
- Legacy admin-only: `/metrics/*`, `/logs/*`, `/shoppulse/*`, `/github/*`
- `POST /mcp/` — MCP tool surface

### Business logic highlights

- **Capability layer** — standard concepts → per-project PromQL; unmapped capabilities are omitted, never fake-zero.
- **Hybrid hypotheses** — deterministic templates gated by available sources/capabilities; optional LLM suggestions validated and capped.
- **Deterministic evaluation** — `_signals_*` rule functions; generic catch-all requires stronger support to prevent over-claiming; HTTP-error rule added after a live-found gap.
- **Evidence normalization** — observations extracted at collection boundary; NaN/Infinity stripped before JSON persistence.

### Background jobs

Embedded async worker polls the investigations table with lease-based claiming; investigations survive restarts (lease expiry → reclaim).

### Error handling & logging

Connector errors degrade gracefully into `investigation_errors[]` — the investigation continues with remaining sources; missing evidence is explicitly reported, never fabricated.

---

## 11. Security and Scalability

- **AuthN/Z**: JWT bearer; admin flag; ownership enforced server-side on every project/investigation endpoint.
- **Data protection**: integration credentials Fernet-encrypted at rest; write-only via API; `.env` files git-ignored; `umask 077` on CI-generated env.
- **API security**: Pydantic validation, query length limits, CORS restricted to `FRONTEND_ORIGINS`, consistent error envelope (no stack leaks).
- **Read-only by construction**: the MCP tool surface contains zero write/remediation tools — the agent cannot mutate observed systems.
- **Prompt-injection defense**: tool output is stored as data, never concatenated into executable context.
- **Secrets management**: GitHub Actions secrets → `.env` on the VPS; no secrets in the repo.
- **Scalability path**: stateless API + Postgres; worker can be split into dedicated processes; queue table can move to Redis/SQS; per-project connectors already isolate load.
- **Backup/recovery**: Supabase managed backups; Alembic migrations are forward-only and replayable.

---

## 12. Testing and Quality Assurance

- **Unit tests**: state reducers, confidence rubric, capability resolution, template gating, budget enforcement, evidence-ID validation, metric classifier (6 tests).
- **API tests**: auth flows, project CRUD/isolation, integration probing, investigation queue contract, admin gating.
- **Graph tests**: routing assertions per incident type with a fake executor.
- **Evaluation framework** (`backend/evaluation/`): 10 live fault-injection scenarios scoring classification accuracy, service identification, evidence coverage, root-cause category, abstention correctness, and citation validity — per-category metrics, no aggregate score that could hide failures.
- **Results**: **296 backend tests passing**; deterministic eval run scored 10/10 classification, 10/10 root-cause category, citation validity 1.0 (zero unsupported claims); two real bugs were found *by* this framework and fixed (generic-evaluator over-claiming; unreachable HTTP-error evaluator).
- Frontend: `tsc --noEmit` clean; manual live verification of register → project → auto-detect → charts → investigation end-to-end.

---

## 13. Deployment and Infrastructure

- **Architecture**: single VPS / Docker host; `docker-compose.prod.yml` runs `opilot-backend` (FastAPI + embedded worker, runs `alembic upgrade head` on start) and `opilot-frontend` (Next.js standalone). Only ports 3002/8000 are public.
- **Containerization**: per-service Dockerfiles (`backend/Dockerfile` python:3.12-slim; `frontend/Dockerfile` node:20 multi-stage with `NEXT_PUBLIC_API_URL` build arg).
- **Database**: Supabase-hosted Postgres — no database container to operate.
- **Environment config**: `.env.production.example` template; real `.env` lives only on the server.
- **CI/CD**: self-hosted GitHub Actions runner on the VPS — push to `main` → secrets materialize `.env` → `compose up -d --build` → backend health check → image prune. No SSH keys, no inbound deploy surface.
- **Networking**: internal docker bridge for service-to-service; monitored systems are external per-project integrations (public URL, Tailscale, VPN — whatever the network allows).
- **Monitoring the platform itself**: `/health` endpoints, structured logs, investigation audit trail; optional TLS via commented Caddy profile.
- Runbook: `deploy/VPS-SETUP.md`.

---

## 14. Results and Impact

- **Delivered a working multi-tenant investigation platform** in ~2 weeks: auth, project CRUD, encrypted integrations, async engine, persistence, dashboard, tests, CI, deployment packaging.
- **Project-agnostic by design**: any app exposing Prometheus + Loki + health + GitHub can be onboarded in minutes via the wizard — zero per-app code.
- **Evidence-first AI**: every root cause cites collected evidence IDs; deterministic confidence prevents hallucinated certainty; LLM assistance is optional and bounded.
- **Quality proven by evaluation**: 296 automated tests + a 10-scenario live evaluation harness that caught two real scoring bugs during development.
- **Safe operations**: strictly read-only integrations, per-project isolation, encrypted credentials — suitable for production-adjacent use without remediation risk.
- **Deployable today**: containerized stack + self-hosted-runner CI + secrets-driven env — one-command deploys on push to main.

*Metrics are reported as measured (test counts, eval scores); no inflated business numbers are claimed.*

---

## 15. Limitations and Future Scope

### Current limitations

- Single embedded worker — fine at current scale; needs a dedicated queue (Redis/RQ, Celery, or SQS) for high investigation volume.
- Evaluation scoring weights Prometheus evidence most heavily; Loki/GitHub evidence is collected and cited but contributes less to hypothesis scoring.
- One LLM provider (Gemini); interface supports others but only Gemini is implemented.
- No real-time alert ingestion — investigations are on-demand (manual trigger), not event-driven.
- Single-region, single-host deployment target.

### Known issues / tech debt

- Capability classifier is naming-convention based — unusual metric names need manual mappings (wizard supports override JSON).
- Dashboard charts poll on load rather than streaming; no websocket live updates.

### Future scope

- Alertmanager/webhook-triggered investigations; scheduled health digests; remediation runbooks with human approval gates; SSO/teams; plugin connectors (Datadog, New Relic, OpenTelemetry); multi-region workers; report export (PDF/Slack).
- Long-term vision: FirstLight as the evidence-and-reasoning layer any engineering team can point at their own stack — investigation as a service, not a per-app tool.
