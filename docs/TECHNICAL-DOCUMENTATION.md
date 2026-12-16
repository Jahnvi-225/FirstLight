# FirstLight — Complete Technical Documentation

> Comprehensive engineering documentation for the FirstLight platform (backend codename: **OpsPilot**). FirstLight is a multi-tenant, AI-assisted DevOps incident investigation platform. It is **project-configurable**: any application that exposes Prometheus metrics, Loki-compatible logs, a health endpoint, and/or a GitHub repository can be onboarded as a project — no per-application code is required.

All integrations are strictly **read-only**. FirstLight observes systems; it can never write, restart, scale, or remediate them.

---

## Table of Contents

1. [Platform Overview](#1-platform-overview)
2. [System Architecture](#2-system-architecture)
3. [Repository Structure](#3-repository-structure)
4. [Backend — REST API](#4-backend--rest-api)
5. [Backend — MCP Tool Surface](#5-backend--mcp-tool-surface)
6. [Backend — Investigation Engine](#6-backend--investigation-engine)
7. [Backend — Persistence & Data Model](#7-backend--persistence--data-model)
8. [Backend — Configuration Reference](#8-backend--configuration-reference)
9. [Frontend](#9-frontend)
10. [Authentication, Authorization & Security](#10-authentication-authorization--security)
11. [Testing & Evaluation](#11-testing--evaluation)
12. [Deployment & CI/CD](#12-deployment--cicd)
13. [Operational Runbook](#13-operational-runbook)
14. [Design Decisions & Trade-offs](#14-design-decisions--trade-offs)
15. [Limitations & Roadmap](#15-limitations--roadmap)
16. [Glossary](#16-glossary)

---

## 1. Platform Overview

### 1.1 What FirstLight is

FirstLight turns a pile of monitoring endpoints into an on-demand incident investigator. A user registers an account, creates a **project** pointing at their application's observability stack, and can then run structured investigations: the engine plans what evidence to collect, queries the project's own Prometheus/Loki/health/GitHub endpoints through a validated read-only tool surface, scores hypotheses deterministically, and produces a report with a probable root cause, confidence score, evidence citations, timeline, and recommendations.

### 1.2 What it is not

- Not a monitoring system — it consumes existing monitoring stacks, it does not replace Prometheus/Grafana/Loki.
- Not an auto-remediation tool — no write actions exist anywhere in the system.
- Not tied to one application — the engine is project-agnostic; metric knowledge comes from per-project configuration and automatic discovery.

### 1.3 Core flows

```
Onboarding:   register → create project → add integrations → test connections → auto-detect metrics
Investigate:  select project → new investigation → queue → engine collects evidence →
              deterministic scoring → report (root cause + confidence + citations)
Observe:      dashboard charts · integration status · investigation history
```

### 1.4 Key guarantees

| Guarantee | Mechanism |
|---|---|
| Read-only | MCP tool surface contains zero write tools; connectors only issue GETs |
| Evidence-first | Every claim cites evidence IDs collected during the run |
| No hallucinated confidence | Confidence is a deterministic rubric; LLM cannot set it |
| Tenant isolation | Per-user projects; ownership enforced on every endpoint; encrypted credentials |
| Honest abstention | "Insufficient evidence" is a first-class, correct outcome |
| Bounded execution | Tool-call budget, iteration cap, per-call timeouts, query cache |

---

## 2. System Architecture

### 2.1 High-level diagram

```
┌────────────────────┐   JWT    ┌───────────────────────────────────────────────┐
│  Next.js frontend  │─────────▶│  FastAPI backend (:8000)                      │
│  React dashboard   │          │                                               │
└────────────────────┘          │  ┌─ REST API (/api/v1)                         │
                                │  │   auth · projects · investigations          │
                                │  │   metrics/logs/github (admin legacy)        │
                                │  ├─ MCP server (/mcp/) — read-only tools      │
                                │  ├─ LangGraph investigation engine             │
                                │  └─ async worker (embedded job queue)          │
                                │         │                                     │
                                │         ▼ per-project connector resolution    │
                                │   Prometheus · Loki · App health · GitHub     │
                                └───────────────────────────────────────────────┘
                                           │
                                           ▼
                              Supabase PostgreSQL
                    users · projects · project_integrations (encrypted creds)
                    investigations · investigation_reports · investigation_evidence
```

### 2.2 Request flow — investigation lifecycle

```
Browser                FastAPI                 DB              Worker/Agent           External
   │                     │                     │                  │                    │
   │ POST /investigations│                     │                  │                    │
   │────────────────────▶│ validate + ownership │                  │                    │
   │                     │────────────────────▶│ insert queued    │                    │
   │ 202 {id}            │                     │                  │                    │
   │◀────────────────────│                     │                  │                    │
   │                     │                     │   poll/claim     │                    │
   │                     │                     │◀─────────────────│                    │
   │                     │                     │   lease + run    │                    │
   │                     │                     │                  │ resolve_project_   │
   │                     │                     │                  │ config(project_id) │
   │                     │                     │                  │ mint context JWT   │
   │                     │                     │                  │ LangGraph run      │
   │                     │                     │                  │  ├─ classify       │
   │                     │                     │                  │  ├─ plan           │
   │                     │                     │                  │  ├─ collect ───────┼──▶ Prometheus/Loki/health/GitHub
   │                     │                     │                  │  ├─ correlate      │
   │                     │                     │                  │  ├─ evaluate       │
   │                     │                     │                  │  ├─ root_cause     │
   │                     │                     │                  │  └─ finalize       │
   │                     │                     │   persist report │                    │
   │                     │                     │◀─────────────────│                    │
   │ GET /{id}/status    │                     │                  │                    │
   │────────────────────▶│────────────────────▶│ completed         │                    │
   │ report JSON         │                     │                  │                    │
   │◀────────────────────│                     │                  │                    │
```

### 2.3 Component responsibilities

| Component | Responsibility |
|---|---|
| **Frontend (Next.js)** | Auth UI, project wizard, dashboards, investigation forms/reports. Holds JWT + selected-project state client-side. |
| **REST API (FastAPI)** | Auth, project/integration CRUD, investigation queue, project-scoped metric queries, admin-gated legacy connector routes. |
| **MCP server** | The *only* tool surface the agent can call. Streamable HTTP at `/mcp/`; per-project connector resolution via signed context token. |
| **Investigation engine (LangGraph)** | Plans evidence collection, executes bounded tool calls, scores hypotheses, assembles report. |
| **Worker** | Embedded async loop claiming queued investigations with DB leases (survives restarts). |
| **Connectors** | Thin async HTTP clients: Prometheus, Loki, generic HTTP health, GitHub, plus profile-specific app connectors. |
| **Persistence** | SQLAlchemy async models + Alembic migrations on Supabase Postgres. |

### 2.4 Data flow principles

1. **Project-scoped everything** — connectors are resolved per project at investigation time; there is no global fallback inside project-scoped runs.
2. **Context token** — each run mints a short-lived signed JWT carrying the project ID; MCP middleware resolves connectors from it, so tools cannot cross project boundaries.
3. **Evidence as data** — tool payloads are stored verbatim (size-capped) plus a normalized observation; they are never concatenated into prompts or tool arguments.
4. **Empty ≠ healthy** — a successful query returning zero results is recorded as `collection_status: "empty"` and surfaces in `missing_evidence`.

---

## 3. Repository Structure

```
FirstLight/
├── README.md                      # project front door
├── docker-compose.prod.yml        # production stack (backend + frontend)
├── .env.production.example        # prod env template
├── .github/workflows/deploy.yml   # self-hosted-runner deploy
├── deploy/VPS-SETUP.md            # VPS + runner runbook
├── docs/
│   ├── FIRSTLIGHT.md              # platform overview doc
│   ├── CASE-STUDY.md              # case study
│   └── TECHNICAL-DOCUMENTATION.md # this file
├── backend/
│   ├── Dockerfile  .dockerignore  requirements.txt  alembic.ini
│   ├── alembic/                   # migrations (versions/)
│   ├── evaluation/                # investigation-quality eval framework
│   ├── docs/                      # agent_architecture.md, investigation_evaluation.md
│   ├── tests/                     # agent/, api/, jobs/, persistence/ + conftest
│   └── src/
│       ├── main.py                # app factory, routers, CORS, worker boot
│       ├── api/
│       │   ├── deps.py            # get_current_user, require_admin
│       │   └── routes/            # auth, projects, investigations,
│       │                          #   metrics, logs, github, shoppulse, health
│       ├── agent/
│       │   ├── graph.py           # StateGraph build + conditional edges
│       │   ├── runner.py          # run_investigation() entrypoint
│       │   ├── state.py           # InvestigationState, EvidenceItem, Hypothesis
│       │   ├── context.py         # contextvars: executor + LLM provider per run
│       │   ├── report.py          # RootCauseReport assembly + validation
│       │   ├── nodes/             # initialize, classify, plan, collect_*,
│       │   │                      #   correlate, evaluate, root_cause,
│       │   │                      #   recommendations, finalize, common
│       │   ├── tools/             # executor.py (MCP wrapper), queries.py
│       │   ├── hypotheses/        # templates.py — deterministic library
│       │   └── llm/               # provider, factory, assist, prompts,
│       │                          #   schemas, gemini_provider, disabled_provider
│       ├── connectors/            # prometheus, loki, github, health, app-specific
│       ├── mcp_server/            # /mcp endpoint + context middleware + tools/
│       ├── services/              # project_config, metric_discovery, auth,
│       │                          #   crypto, jobs (queue/worker)
│       ├── persistence/           # models.py, repository.py, db.py
│       ├── schemas/               # pydantic models (auth, projects, investigation)
│       └── config/settings.py     # pydantic-settings
└── frontend/
    ├── Dockerfile  .dockerignore  next.config.ts  package.json
    └── src/
        ├── app/
        │   ├── (public)/          # landing, login, register
        │   └── (app)/             # dashboard, projects(+new), incidents,
        │                          #   investigations(+new,[id]), infrastructure,
        │                          #   settings — all behind auth layout
        ├── components/            # Sidebar, UI primitives (Card, badges, etc.)
        └── lib/                   # api.ts, auth.ts, project.ts, types.ts, theme.ts
```

---

## 4. Backend — REST API

Base URL: `http://<host>:8000` · Interactive docs: `/docs` (Swagger UI), `/redoc`, spec at `/openapi.json`.

All `/api/v1/*` routes except `auth/register|login` require `Authorization: Bearer <JWT>`.

### 4.1 Auth — `/api/v1/auth`

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/register` | public | Create account → returns JWT + user (`is_admin`) |
| POST | `/login` | public | Email+password → JWT + user |
| GET | `/me` | user | Current user profile + `is_admin` |

### 4.2 Projects — `/api/v1/projects` (owner-only)

| Method | Path | Description |
|---|---|---|
| GET | `/` | List caller's projects |
| POST | `/` | Create project `{name, environment?, description?, profile?, context?}` |
| GET | `/{id}` | Project detail (includes `context`) |
| PUT | `/{id}` | Update name/env/description/profile/context |
| PATCH | `/{id}` | Partial update |
| DELETE | `/{id}` | Delete project + integrations + investigations cascade |
| GET | `/{id}/status` | Project + integration connection statuses |
| GET | `/{id}/integrations` | Integration list (no secrets) |
| PUT | `/{id}/integrations/{type}` | Upsert integration `{url, credentials?}` — **auto-probes** and stores real `connection_status` |
| DELETE | `/{id}/integrations/{type}` | Remove integration |
| POST | `/{id}/integrations/{type}/test` | Re-test connection |
| POST | `/{id}/detect-metrics` | Read Prometheus catalog → generate capability→PromQL mappings into `context.metrics.mappings` (user mappings win) |
| GET | `/{id}/metrics/query-range?query=&start=&end=&step=` | **Project-scoped PromQL range query** — powers dashboard charts; same ownership rules |

Integration `type` ∈ `prometheus | loki | app_health | github`. Credentials are Fernet-encrypted at rest and **write-only** — never returned by any endpoint.

### 4.3 Investigations — `/api/v1/investigations`

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/` | user (project_id required unless admin) | Queue investigation → `202 {investigation_id, status:"queued"}` |
| GET | `/` | user | List investigations — non-admins see only their projects'; filters: `project_id`, `status`, `incident_type`, `limit`, `offset` |
| GET | `/{id}` | owner/admin | Full investigation + report |
| GET | `/{id}/status` | owner/admin | Poll status during execution |

**Create body:** `incident_type` (`api_failure|api_5xx|latency|db_issue|payment_failure|deployment_regression|container_failure|job_failure|auto|unknown`), `incident_description`, `severity?`, `affected_services?`, `window_minutes?` (default 30), `project_id?`.

### 4.4 Legacy global connector routes — **admin only**

Mounted with `Depends(require_admin)`; expose the env-global monitoring target (401 unauthenticated / 403 non-admin):

- `/api/v1/metrics/query`, `/api/v1/metrics/query-range` — PromQL
- `/api/v1/logs/labels`, `/logs/labels/{name}/values`, `/logs/query`, `/logs/errors` — LogQL
- `/api/v1/connectors/{prometheus,loki,shoppulse}/health` — connector reachability
- `/api/v1/shoppulse/health/{live,ready,details}`, `/shoppulse/build`, `/shoppulse/faults` — app health + deployment identity + fault catalog (profile-specific app)
- `/api/v1/github/repository`, `/github/commits[?limit&branch&since&until]`, `/github/commits/latest`, `/github/commits/{sha}`

### 4.5 Platform

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness + version |
| ALL | `/mcp/` | MCP server (Streamable HTTP) — see §5 |

### 4.6 Error model

Consistent envelope: `{"error": {"code": "...", "message": "..."}}`. Codes include `UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `VALIDATION_ERROR`, `NO_PROMETHEUS`, `PROMETHEUS_ERROR`, `UPSTREAM_ERROR`, `RATE_LIMITED`.

---

## 5. Backend — MCP Tool Surface

The agent never touches connectors directly. It calls tools on FirstLight's own MCP server (`/mcp/`, Streamable HTTP). Each investigation carries a **signed context JWT** (`X-OpsPilot-Context` header); MCP middleware resolves the project's connector config from it — tools are automatically project-scoped.

### 5.1 Registered tools

| Tool | Source | Purpose |
|---|---|---|
| `prometheus_query` | prometheus | Instant PromQL query |
| `prometheus_range_query` | prometheus | Range PromQL (`start`,`end`,`step`) |
| `loki_query` | loki | LogQL range query → parsed `LogEntry` items |
| `loki_search_errors` | loki | Error-level logs for a container/pattern |
| `loki_get_labels` | loki | Label names/values discovery |
| `app_health_check` | app_health | GET project health endpoint (tries `/health`, `/health/live`, `/health/ready`, `/api/health`) |
| `github_get_repository` | github | Repo metadata |
| `github_get_commits` | github | Commits in window (`branch`,`since`,`until`,`limit`) |
| `github_get_commit_details` | github | Commit detail + changed files |
| `shoppulse_health` / `shoppulse_build_info` / `shoppulse_fault_catalog` | app-specific | Enabled only for compatible project profiles — health details, build identity, active-fault catalog |

All tools are read-only GETs. Results are wrapped as `EvidenceItem`s with provenance.

### 5.2 Executor guarantees (`agent/tools/executor.py`)

- **Budget** — `TOOL_BUDGET` (default 40 calls) hard cap per investigation.
- **Timeouts** — per-call timeout derived from `http_timeout_seconds`.
- **Cache** — identical `(tool, args)` calls within a run return cached results (no duplicate evidence).
- **Structured errors** — connector failures return error objects, never crash the graph.

---

## 6. Backend — Investigation Engine

### 6.1 Graph pipeline (`agent/graph.py`)

```
START → initialize_investigation → classify_incident → plan_investigation
      → collect_metrics ┐
      → collect_logs   ├→ (join) → budget check ─┬─ iterate ≤2 → plan (refine)
      → collect_app_health                       └─ done → correlate_evidence
      → collect_deployment_changes                          → evaluate_hypotheses
                                                                 ├─ gaps & budget → plan
                                                                 └─ sufficient → generate_root_cause
                                                                              → generate_recommendations
                                                                              → finalize_investigation → END
```

### 6.2 Node responsibilities

| Node | What it does |
|---|---|
| `initialize` | Defines investigation window around `detected_at`, seeds budget/iteration, injects `project_context` (architecture, metric mappings, log config) |
| `classify` | Normalizes incident type/severity (keyword rules; `auto`/`unknown` trigger template detection); seeds hypotheses from gated templates; optional LLM classification |
| `plan` | Selects next evidence targets from open hypotheses **and available project capabilities**; enforces tool budget |
| `collect_metrics` | Universal probes (`up`, series count) + capability-driven PromQL from `context.metrics.mappings` |
| `collect_logs` | Configured error patterns + universal LogQL scans |
| `collect_app_health` | Project health endpoint; profile-gated extras (build info, fault catalog) |
| `collect_deployment_changes` | Commits in window; build-SHA correlation when available |
| `correlate` | Merges evidence into a time-ordered timeline; flags temporal overlaps (correlation ≠ causation) |
| `evaluate` | Deterministic `_signals_*` scoring per hypothesis; optional LLM assessment (promotion-only, citation-validated) |
| `root_cause` | Picks best-supported hypothesis → probable root cause text; explicit "undetermined" when nothing is supported |
| `recommendations` | Diagnostic + corrective suggestions (explicitly non-automated) |
| `finalize` | Assembles `RootCauseReport`, computes duration, lists `missing_evidence` |

### 6.3 State model (`agent/state.py`)

`InvestigationState` (TypedDict) carries: incident fields, `project_id`, `project_context`, `project_integrations` flags, `project_profile`, `collected_evidence[]`, `investigation_hypotheses[]`, `investigation_errors[]`, `iteration`, `tool_call_count`, budgets, `llm_assisted_stages`, timeline, report fields.

**EvidenceItem** — `id`, `source` (prometheus/loki/app/github), `tool`, `query` (exact args, audit), `timestamp`, `time_range`, `summary`, `data` (raw payload, ≤50KB), `truncated`, `error`, plus standard fields: `evidence_type` (metric/log/health/change/deployment/state/other), `capability`, `service`, `observation` (normalized value/status), `collection_status` (success/empty/error), `project_id`.

**Hypothesis** — `id`, `description`, `supporting`/`contradicting` evidence IDs, `status` (open/supported/refuted/inconclusive), `confidence_contribution`, `llm_reasoning`.

### 6.4 Metric capability layer

The engine reasons in **12 standard capabilities** rather than raw metric names:

`http_request_rate` · `http_error_rate` · `http_request_latency` · `database_query_duration` · `database_connection_pressure` · `cpu_utilization` · `memory_utilization` · `network_activity` · `background_job_failures` · `background_job_duration` · `payment_request_rate` · `payment_failure_rate`

Each capability maps to PromQL via `context.metrics.mappings[capability].queries[]` (`instant` and/or `range` expressions). Resolution order: **project context → profile defaults → nothing** (unmapped capabilities are omitted — never treated as zero/healthy).

### 6.5 Automatic metric discovery (`services/metric_discovery.py`)

`POST /projects/{id}/detect-metrics`:

1. Queries `GET /api/v1/label/__name__/values` on the project's Prometheus.
2. Classifies each metric name via ordered rules — histograms (`*_bucket`) → `histogram_quantile(0.95, …)`, counters (`*_total`) → `sum(rate(…[5m]))`, gauges → `sum(…)`; filters monitoring-infra noise (`prometheus_*`, `grafana_*`, `loki_*`, `cadvisor_*`…) and ranks app-prefixed metrics above exporter metrics.
3. Merges generated mappings into `context.metrics.mappings` — **explicit user mappings always win**.

### 6.6 Hypothesis engine (`agent/hypotheses/templates.py`)

- **27 deterministic templates** across 9 categories: application failures, HTTP error spikes, HTTP latency, database failures/performance, infrastructure pressure, deployment regressions, external dependencies, background jobs, and profile-gated fault-injection templates.
- Every template declares `required_sources` + `required_capabilities`; `template_investigable()` gates on what the project can actually evidence (integrations present, capabilities mapped, profile match).
- `select_templates()`: typed incidents → keyword-matched subset (fallback: all investigable); `auto`/`unknown` → all investigable.
- **LLM suggestions** (optional): schema-validated, deduplicated, capped at 5, carry `llm_reasoning` provenance, and **cannot declare support** — deterministic evaluation stays authoritative.

### 6.7 Deterministic evaluation (`agent/nodes/evaluate.py`)

Each hypothesis's description is matched to a `_signals_*` rule function which returns `(support, contradicted)`:

| Rule keywords | Evaluator | Signals (examples) |
|---|---|---|
| fault/injection | `_signals_fault` | active fault catalog, fault log lines |
| deploy/commit/regression/build | `_signals_deploy` | commit count, commit details, build info |
| database/db/pool/query/lock | `_signals_db` | `database_connection_pressure` (+2), `database_query_duration` (+1), DB health check |
| payment/checkout/charge | `_signals_payment` | `payment_failure_rate` (+2), `payment_request_rate` (+1), payment logs |
| container/cpu/memory/crash | `_signals_container` | cpu/memory capabilities, `up==0` targets, degraded health |
| job/worker/queue/background | `_signals_job` | `background_job_failures` (+2), duration/processed |
| latency/slow/timeout | `_signals_latency` | http/db latency + pool capabilities |
| 5xx/http/endpoint/error rate | `_signals_http_error` | `http_error_rate` (+2), error logs (+1), degraded health (+1) |
| dependency/downstream + fallback | `_signals_generic` | loki error count, `http_error_rate` — **threshold 3** |

- Threshold: `support >= 2` → `supported` (contribution `min(0.3, 0.1×support)`); `1` → inconclusive (0.05); `0` → inconclusive (0.0); contradicted+0 → refuted.
- The generic catch-all requires **3** so weak ambient signals can't manufacture a root cause.
- `_capability_signal()` checks capability-tagged evidence first, `_metric_signal()` falls back to metric-name matching — scoring works for any project with mappings.

### 6.8 Confidence & reporting

- Root cause is produced **only** from `supported` hypotheses; otherwise explicit undetermined text.
- Confidence rubric (deterministic): supporting sources + hypothesis strength + temporal alignment + direct-causation signal − contradictions − missing critical evidence, clamped `[0, 0.95]`. Bands: `<0.3` insufficient, `0.3–0.6` low, `0.6–0.85` moderate, `>0.85` high.
- Finalize validates every `probable_root_cause` cites ≥1 evidence ID; `missing_evidence[]` lists planned-but-empty/failed collections.

### 6.9 Bounded execution

- `MAX_ITERATIONS` = 2 re-planning cycles; `TOOL_BUDGET` = 40 MCP calls; per-call timeouts; 50KB payload cap per evidence item; non-finite metric values (NaN/Inf) stripped before persistence.
- Investigation timeout 120s; worker lease 900s; max 2 attempts.

---

## 7. Backend — Persistence & Data Model

Supabase PostgreSQL via SQLAlchemy async + Alembic. **No local DB fallback** — Supabase is the only persistence path.

### 7.1 Tables

| Table | Key columns | Notes |
|---|---|---|
| `users` | id, email (unique), password_hash, is_admin, created_at | bcrypt-hashed passwords |
| `projects` | id (`prj_*`), user_id FK, name, environment, description, profile, context (JSONB), timestamps | `context` = architecture/metric mappings/log config/investigation prefs |
| `project_integrations` | id, project_id FK, type, base_url, credentials_encrypted, connection_status, last_tested_at, last_error | credentials never leave the backend decrypted |
| `investigations` | id (`inv_*`), project_id FK, incident_type, incident_description, severity, status (queued/running/completed/failed), mode, window_minutes, affected_services, tool_call_count, iterations, llm_assisted_stages, investigation_errors, worker_id, lease_expires_at, attempt_count, duration_seconds | async job record |
| `investigation_reports` | id, investigation_id FK, probable_root_cause, confidence, summary, observed_symptoms, missing_evidence, supporting/contradictory_evidence_ids, recommendations, timeline, full_report (JSONB) | one per investigation |
| `investigation_evidence` | id (`ev_*`), investigation_id FK, project_id, source, tool, query, evidence_type, capability, service, observation (JSONB), collection_status, timestamp, time_range, truncated, error | full audit trail |

### 7.2 Migrations

`backend/alembic/versions/` — applied via `alembic upgrade head` (locally and automatically at container start). Key migrations: users/projects/integrations, project profile, project context, evidence model fields.

### 7.3 Repository pattern

`persistence/repository.py` — async query helpers; investigation queue uses `SELECT … FOR UPDATE SKIP LOCKED` semantics via lease columns (`worker_id`, `lease_expires_at`) so only one worker claims a job.

---

## 8. Backend — Configuration Reference

All settings are env-driven via `pydantic-settings` (`src/config/settings.py`), `.env` at `backend/.env` (git-ignored).

| Env var | Default | Purpose |
|---|---|---|
| `APP_NAME` / `APP_ENV` / `APP_VERSION` | OpsPilot / development / 0.1.0 | Identity |
| `DATABASE_URL` | local placeholder | **Supabase** `postgresql+asyncpg://…?ssl=require` — required |
| `SUPABASE_URL` / `SUPABASE_CONNECTION_STRING` | — | Supabase project info (informational/compat) |
| `JWT_SECRET` | — | **Required** — signs access tokens |
| `JWT_ALGORITHM` / `ACCESS_TOKEN_TTL_MINUTES` | HS256 / 1440 | Token config |
| `ENCRYPTION_KEY` | — | **Required** — Fernet key for integration credentials |
| `ADMIN_EMAILS` | `jahnvi.mechlin11@gmail.com` | Comma-separated admin list |
| `FRONTEND_ORIGINS` | localhost:3002 | CORS allowlist (comma-separated) |
| `PROMETHEUS_URL` / `LOKI_URL` / `SHOPPULSE_API_URL` / `SHOPPULSE_DEMO_TOKEN` | localhost defaults | **Legacy env-global target** — admin-only routes |
| `GITHUB_REPO_OWNER` / `_NAME` / `_BRANCH` / `_API_URL` / `_TOKEN` | — | Default GitHub integration for legacy target + agent fallback |
| `HTTP_TIMEOUT_SECONDS` | 10 | Connector HTTP timeout |
| `MCP_URL` | `http://localhost:8000/mcp/` | Agent→MCP endpoint |
| `INVESTIGATION_TIMEOUT_SECONDS` | 120 | Per-investigation cap |
| `EVIDENCE_PAYLOAD_MAX_BYTES` | 51200 | Per-evidence size cap |
| `LLM_ENABLED` | false | Master switch for LLM assistance |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | — / gemini-2.0-flash | LLM provider |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_EVIDENCE_ITEMS` | 30 / 30 | LLM bounds |
| `WORKER_POLL_INTERVAL_SECONDS` / `_CONCURRENCY` / `_LEASE_SECONDS` / `_MAX_ATTEMPTS` / `_SHUTDOWN_GRACE_SECONDS` | 1.0 / 1 / 900 / 2 / 30 | Embedded worker tuning |

Generate secrets:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"          # JWT_SECRET
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # ENCRYPTION_KEY
```

---

## 9. Frontend

Next.js 15 (App Router) + TypeScript + Tailwind + Recharts + Lucide. Two route groups:

### 9.1 `(public)` — unauthenticated

- `/` — landing page
- `/login`, `/register` — JWT auth forms

### 9.2 `(app)` — authenticated shell (`layout.tsx` + `Sidebar.tsx`)

| Route | Purpose |
|---|---|
| `/dashboard` | Overview — engine/MCP health, project integrations, metric charts (classic 4-chart view when the project's Prometheus exposes the standard metrics, else per-capability charts via `query-range`), recent investigations |
| `/projects` | Project cards with integration status counts; select → sets `localStorage` selected project + fires `PROJECT_CHANGE_EVENT` |
| `/projects/new` | 3-step wizard: details → integrations (URL + write-only credentials + Test Connection) → review with **Auto-detect** (metric discovery) + optional capability-mapping JSON override |
| `/incidents` | Investigation list scoped to selected project; empty state when none |
| `/investigations/new` | Incident form — type dropdown (api_failure, api_5xx, latency, db_issue, payment_failure, deployment_regression, container_failure, job_failure, auto, unknown), description, severity, window; locked to selected project |
| `/investigations/[id]` | Full report — status banner, root cause, confidence bar, symptoms, timeline, recommendations, expandable evidence items |
| `/infrastructure` | Selected project's integration statuses (Title Case labels); admin additionally sees legacy connector detail, app health details, build info, GitHub repo + commits |
| `/settings` | Selected project summary, backend connection info, safety model |

### 9.3 Client architecture

- `lib/api.ts` — typed `request()` wrapper injecting `Authorization: Bearer`; all endpoints typed.
- `lib/auth.ts` — token + user (incl. `is_admin`) storage.
- `lib/project.ts` — `getSelectedProjectId()`, `PROJECT_CHANGE_EVENT` — every page re-scopes on project change.
- `lib/theme.ts` + `globals.css` — light/dark via `html[data-theme]` CSS remaps; use remapped utilities (`bg-gray-950`, `text-gray-300`, `border-edge`) — avoid unremapped opacity variants like `bg-gray-950/50`.
- `useAsync` hook pattern — load/error/reload per page section; silent refetches on completion to avoid loader flashes.

---

## 10. Authentication, Authorization & Security

### 10.1 AuthN

- Email+password → bcrypt hash; JWT (HS256, configurable TTL, default 24h) returned at login/register; `GET /me` refreshes `is_admin`.
- Frontend stores token + user client-side; all API calls carry the bearer header.

### 10.2 AuthZ

- `ADMIN_EMAILS` (default `jahnvi.mechlin11@gmail.com`) → `is_admin` on user responses.
- `require_admin` dependency guards legacy env-global routers → **401** unauthenticated, **403** non-admin.
- Project-less investigations: admin-only (403 otherwise).
- Ownership: `_get_owned_project` on every project/investigation path — cross-user access returns **404** (no existence leak).
- Investigation list/detail/status filter by caller's project ownership.

### 10.3 Data protection

- Integration credentials: Fernet-encrypted (`services/crypto.py`) before DB write; decrypted only inside connector resolution — never serialized to API responses.
- `.env` files git-ignored; CI writes `.env` with `umask 077` from GitHub secrets.
- Evidence payloads capped at 50KB; PromQL/LogQL inputs validated (length, charset) before hitting connectors.

### 10.4 Safety model

- **Read-only tool surface** — zero write/remediation tools exist in MCP or REST.
- **Prompt-injection defense** — evidence/log/commit content is stored as data; never becomes tool arguments or executable context.
- **LLM constraints** — schema-validated outputs only; can promote inconclusive→supported solely with valid evidence citations; cannot refute deterministic results, invent evidence, or change confidence.
- **CORS** — restricted to `FRONTEND_ORIGINS`.
- **Deterministic authority** — `LLM_ENABLED=false` yields a fully functional engine.

---

## 11. Testing & Evaluation

### 11.1 Test suite — `backend/tests/` (~296 tests, all external HTTP mocked)

| Area | Coverage |
|---|---|
| `tests/agent/` | graph routing per incident type (fake executor), hypothesis template gating, capability query resolution, executor budget/cache, LLM provider factory + schema validation |
| `tests/api/` | auth register/login/me, project CRUD + isolation (404s), integration probing, investigation queue contract, admin gating (conftest admin override) |
| `tests/test_evaluation.py` | eval scenario loading, classification/root-cause scoring, capability-signal unit tests, abstention correctness |
| `tests/test_metric_discovery.py` | classifier rules (histogram/counter/gauge, infra-noise filtering, app-prefix ranking) |
| `tests/jobs/`, `tests/persistence/` | worker claim/lease/retry, repository queries |

Run: `cd backend && .\.venv\Scripts\python -m pytest` — currently **296 passing**.

Frontend: `cd frontend && npx tsc --noEmit` — clean.

### 11.2 Evaluation framework — `backend/evaluation/`

Repeatable investigation-quality harness:

- `evaluation/scenarios/*.json` — 10 scenarios (incident description, expected type/services/sources/root-cause categories, `expect_undetermined` flag).
- `evaluation/runner.py` — loads scenarios, optionally activates faults (`--live`), generates traffic, invokes `run_investigation()` in-process, scores, **always resets faults in `finally`**.
- `evaluation/scoring.py` — per-category metrics (no single aggregate): classification accuracy, service identification, evidence-source coverage, root-cause category, abstention correctness, citation validity, unsupported claims, duration/tool-calls/iterations.
- Modes: `deterministic` (LLM off) vs `llm` (auto-skips without `GEMINI_API_KEY` — never fabricates).
- Reports → `evaluation/reports/eval_{mode}_{ts}.json` + markdown.

Latest deterministic live run: **10/10 classification, 10/10 root-cause category, citation validity 1.0**. The framework caught two real bugs during development (generic-evaluator over-claiming; unreachable HTTP-error evaluator) — both fixed with regression tests.

---

## 12. Deployment & CI/CD

### 12.1 Production topology — one VPS

`docker-compose.prod.yml` (repo root):

| Service | Image | Ports | Notes |
|---|---|---|---|
| `opilot-backend` | `backend/Dockerfile` (python:3.12-slim) | `8000` | Runs `alembic upgrade head` then uvicorn; embedded worker (`WORKER_EMBEDDED_ENABLED=true`) |
| `opilot-frontend` | `frontend/Dockerfile` (node:20 multi-stage) | `3002` | `NEXT_PUBLIC_API_URL` build arg — baked into bundle |

Only these two ports are public; everything else is external per-project integrations. Optional commented `caddy` profile for TLS.

### 12.2 Dockerfiles

- **backend**: slim Python → pip install → alembic migrations → uvicorn. `.dockerignore` excludes `.venv`, `.env`, tests.
- **frontend**: node build → standalone Next.js output; `NEXT_PUBLIC_API_URL` must be the **public** backend URL at build time.

### 12.3 CI/CD — self-hosted runner

`.github/workflows/deploy.yml`:

- **Trigger**: push to `main` (or `workflow_dispatch`), concurrency-locked.
- **Runner**: `runs-on: self-hosted` — the runner executes **on the VPS itself**; no SSH keys or inbound deploy access.
- **Steps**: checkout → write `.env` from GitHub secrets (`umask 077`, fails fast on missing required secrets) → `docker compose -f docker-compose.prod.yml --env-file .env up -d --build` → poll `localhost:8000/health` (2.5 min, dumps logs on failure) → `docker image prune -f`.
- Secret names avoid the reserved `GITHUB_` prefix → `REPO_OWNER`, `REPO_NAME`, `REPO_BRANCH`, `REPO_TOKEN` (mapped to backend `GITHUB_*` env names in the generated `.env`).

Full secret list + runner setup: `deploy/VPS-SETUP.md` §4.

### 12.4 Environment management

- `.env.production.example` → server `.env` (manual) **or** GitHub secrets → CI-generated `.env` (automated). Never committed.
- Required secrets: `PUBLIC_BACKEND_URL`, `FRONTEND_ORIGINS`, `OPILOT_DATABASE_URL`, `OPILOT_SUPABASE_URL`, `OPILOT_SUPABASE_CONNECTION_STRING`, `OPILOT_JWT_SECRET`, `OPILOT_ENCRYPTION_KEY`, `OPILOT_ADMIN_EMAILS`, `REPO_*` (4), plus optional `LLM_*`, `GEMINI_*`, timeout knobs.

---

## 13. Operational Runbook

### 13.1 Local development

```powershell
# ShopPulse-free local run — point projects at any reachable monitoring stack
cd backend; .\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn src.main:app --port 8000   # API + worker + /docs + /mcp
cd frontend; npm run dev                                    # :3002
```

### 13.2 Health checks

- `GET /health` — app liveness
- `GET /api/v1/investigations/health`-style engine status via dashboard's engine card (`investigationHealth` → engine status, MCP reachable, tool count)
- Per-project: `GET /api/v1/projects/{id}/status` — integration connection states
- Docker: `docker compose -f docker-compose.prod.yml ps`

### 13.3 Common issues

| Symptom | Likely cause | Fix |
|---|---|---|
| Register/login 404 | Backend running stale branch/code | Restart uvicorn on current branch |
| Charts "No metric data" | Project has no Prometheus integration, or classic metric names absent | Check `/projects/{id}/status`; run Auto-detect; capability charts appear when mappings exist |
| Investigation stuck `queued` | Worker not running / lease expired | Check backend logs; `WORKER_EMBEDDED_ENABLED=true`; restart backend |
| "Undetermined" report | Genuinely insufficient evidence OR evaluator gap | Inspect `missing_evidence` + evidence list; verify capability mappings exist |
| 403 on legacy routes | Expected for non-admin | Use project-scoped paths; admin = `ADMIN_EMAILS` |
| Deploy workflow fails "Missing secret" | Empty required GitHub secret | Add/update the named secret; re-run workflow |
| Frontend can't reach API after deploy | `PUBLIC_BACKEND_URL` wrong at build time | Fix secret → redeploy (it's baked into the bundle) |

### 13.4 Database operations

- Migrations: `cd backend && alembic upgrade head` (auto in container).
- Reset project data: delete rows from `investigation_evidence → investigation_reports → investigations → project_integrations → projects` (FK order).
- Never run destructive SQL without explicit confirmation.

---

## 14. Design Decisions & Trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| Agent talks to own MCP server, not connectors directly | One validated tool surface; auditability; per-project scoping via context token | Extra hop; MCP session lifecycle must be managed per run |
| LangGraph StateGraph | Explicit typed state, conditional routing, bounded loops, resumable | Learning curve; graph debugging needs state inspection |
| Custom LLM provider layer (not LangChain) | Thin `generate_or_none` + schemas; swappable providers; deterministic fallback | Reimplementing some LangChain conveniences |
| Deterministic evaluation authoritative | Trustworthy confidence; LLM cannot hallucinate support | Requires maintaining `_signals_*` rules per hypothesis category |
| Capability layer over raw metric names | Project-agnostic engine; auto-discovery | Naming-convention classifier can miss unconventional metrics (manual override exists) |
| Supabase-only persistence | Zero DB ops; managed backups | Vendor dependency; no offline mode |
| Embedded worker in API process | Simple deploy (one container); fine at current scale | Not horizontally scalable — split later if needed |
| Self-hosted runner deploy | No SSH keys/inbound surface; secrets stay in GitHub+VPS | Runner must be maintained on the host |
| Read-only everywhere | Safe to point at production systems | No automated remediation (intentional) |

---

## 15. Limitations & Roadmap

### Current limitations

- Single embedded worker (`WORKER_CONCURRENCY=1`) — adequate for demo/SMB scale; needs a real queue for high volume.
- Evaluation scoring is Prometheus-centric — Loki/GitHub evidence is collected and cited but weighted less.
- One LLM provider implemented (Gemini); interface supports more.
- Investigations are on-demand — no alert-triggered or scheduled runs.
- Dashboard charts poll on load; no live streaming.
- Single-region, single-host production target; no HA.

### Roadmap candidates

Alert ingestion (Alertmanager/webhooks), scheduled investigations, remediation runbooks with human approval, SSO/teams, additional LLM providers, plugin connectors (Datadog/New Relic/OTel), dedicated job queue, report export (PDF/Slack), multi-region workers.

---

## 16. Glossary

| Term | Meaning |
|---|---|
| **Project** | A monitored application + its integrations + optional context/mappings |
| **Integration** | A typed connector config (prometheus/loki/app_health/github) with encrypted credentials |
| **Capability** | Standard metric concept (e.g., `http_error_rate`) mapped to project-specific PromQL |
| **Evidence item** | One observed fact with provenance (source, tool, query, timestamp, observation) |
| **Hypothesis** | An interpretation under test — scored, never assumed |
| **MCP** | Model Context Protocol — the read-only tool protocol the agent uses |
| **Context token** | Signed per-investigation JWT scoping MCP connector resolution to one project |
| **Profile** | Backend-only project classification (`generic` default; specialized profiles add built-in mappings/tools) — not exposed in UI |
| **Admin target** | Legacy env-global connector set, gated to `ADMIN_EMAILS` |
| **Deterministic engine** | Investigation mode with `LLM_ENABLED=false` — fully functional without AI |
