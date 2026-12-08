# OpsPilot

Agentic AI + observability platform for DevOps incident investigation. This backend (Milestone 3.1) provides a modular, read-only integration layer that talks to monitoring systems over their HTTP APIs — starting with **Prometheus**.

OpsPilot observes applications (currently **ShopPulse**, the demo e-commerce backend in `../Dummy_Project`) through existing APIs only. It never writes to, restarts, or modifies any observed system.

## Tech stack

Python 3.14+ · FastAPI · Uvicorn · HTTPX (async) · Pydantic v2 + pydantic-settings · pytest + pytest-asyncio

## Project structure

```
backend/
├── src/
│   ├── main.py                  # FastAPI app factory/entrypoint
│   ├── api/routes/
│   │   ├── health.py            # GET /health
│   │   └── metrics.py           # connector health + PromQL endpoints
│   ├── config/settings.py       # pydantic-settings (env-driven)
│   ├── connectors/prometheus.py # async Prometheus HTTP client
│   ├── schemas/monitoring.py    # request/response models
│   └── services/                # (reserved for later milestones)
├── tests/                       # unit tests (mocked HTTP, no live deps)
├── .env / .env.example          # configuration
└── requirements.txt
```

## Setup (Windows PowerShell)

```powershell
cd C:\Users\JahnviD\FirstLight\OpsPilot\backend

# create + activate virtualenv
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# install dependencies
pip install -r requirements.txt

# configure (copy example if needed)
copy .env.example .env
```

`.env` points at the ShopPulse monitoring stack (defaults work when ShopPulse is running via `docker compose up -d` in `../Dummy_Project`):

```env
PROMETHEUS_URL=http://localhost:9090
LOKI_URL=http://localhost:3100
SHOPPULSE_API_URL=http://localhost:3000
GITHUB_REPO_OWNER=Jahnvi-225
GITHUB_REPO_NAME=FirstLight
GITHUB_BRANCH=main
HTTP_TIMEOUT_SECONDS=10
```

## Run

```powershell
uvicorn src.main:app --reload --port 8000
```

- API: http://localhost:8000
- Swagger UI: http://localhost:8000/docs
- OpenAPI JSON: http://localhost:8000/openapi.json

## Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/health` | App liveness + version |
| GET | `/api/v1/connectors/prometheus/health` | Live check against Prometheus `/-/healthy` |
| GET | `/api/v1/metrics/query?query=up` | Instant PromQL query |
| POST | `/api/v1/metrics/query-range` | Range query `{query, start, end, step}` |
| GET | `/api/v1/connectors/loki/health` | Live check against Loki `/ready` |
| GET | `/api/v1/logs/labels` | All Loki label names |
| GET | `/api/v1/logs/labels/{name}/values` | Values for one label |
| POST | `/api/v1/logs/query` | LogQL range query `{query, start, end, limit, direction}` |
| POST | `/api/v1/logs/errors` | Error-level logs for a container (default `shoppulse-api`) |
| GET | `/api/v1/connectors/shoppulse/health` | ShopPulse API reachability (`/health/live`) |
| GET | `/api/v1/shoppulse/health/live` | Liveness + build identity |
| GET | `/api/v1/shoppulse/health/ready` | Readiness incl. DB check (mirrors upstream 503) |
| GET | `/api/v1/shoppulse/health/details` | Full `/api/health` payload |
| GET | `/api/v1/shoppulse/build` | `{version, build_id, git_sha}` deployment identity |
| GET | `/api/v1/shoppulse/faults` | Fault scenario catalog + active faults (needs demo token) |
| GET | `/api/v1/connectors/github/health` | GitHub API + repo accessibility |
| GET | `/api/v1/github/repository` | Repo metadata (name, default branch, visibility) |
| GET | `/api/v1/github/commits?limit=10` | Recent commits (`branch`, `since`, `until` filters) |
| GET | `/api/v1/github/commits/latest` | Most recent commit on configured branch |
| GET | `/api/v1/github/commits/{sha}` | Commit detail + changed-file summaries |
| ALL | `/mcp/` | MCP server (Streamable HTTP) - see below |

### Examples

```powershell
# app health
curl http://localhost:8000/health

# is Prometheus reachable?
curl http://localhost:8000/api/v1/connectors/prometheus/health

# instant query - ShopPulse API request rate
curl "http://localhost:8000/api/v1/metrics/query?query=sum(rate(shoppulse_http_requests_total[5m]))"

# range query - last hour of API latency p95
curl -X POST http://localhost:8000/api/v1/metrics/query-range `
  -H "content-type: application/json" `
  -d '{"query":"histogram_quantile(0.95,sum(rate(shoppulse_http_request_duration_seconds_bucket[5m])))","start":<unix>,"end":<unix>,"step":"60s"}'
```

Error responses use a consistent envelope: `{"error": {"code": "...", "message": "..."}}` with appropriate HTTP status codes (400 invalid query, 422 validation, 502 upstream unreachable/error).

## Tests

```powershell
pytest            # unit tests only - all HTTP mocked, no Prometheus needed
```

### Live integration check (requires ShopPulse stack running)

```powershell
# 1. Prometheus health via OpsPilot
curl http://localhost:8000/api/v1/connectors/prometheus/health

# 2. real query
curl "http://localhost:8000/api/v1/metrics/query?query=up"
```

Or directly against Prometheus: `curl "http://localhost:9090/api/v1/query?query=up"`

### Loki connector

`LokiConnector` (`src/connectors/loki.py`) is a reusable async read-only client for Loki's HTTP API:

- `GET /ready` → health (reachable, status_code, latency_ms)
- `GET /loki/api/v1/labels` → label names
- `GET /loki/api/v1/label/{name}/values` → label values (name validated)
- `GET /loki/api/v1/query_range` → LogQL range queries; unix-second start/end converted to ns, `limit` 1–1000, `direction` forward/backward
- `search_errors(container=...)` → helper producing `{container="<name>"} | json | level="error"`

Log lines are parsed into `LogEntry {timestamp, line, labels, parsed_fields}` — JSON log lines (like ShopPulse's) get `parsed_fields` populated (`level`, `message`, `requestId`, `endpoint`, `status`, `durationMs`); plain-text lines return `parsed_fields: null`.

#### LogQL examples (PowerShell)

```powershell
# labels + container values
curl http://localhost:8000/api/v1/logs/labels
curl http://localhost:8000/api/v1/logs/labels/container/values

# recent API logs (unix seconds for start/end)
$end = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$start = $end - 3600
curl -X POST http://localhost:8000/api/v1/logs/query -H "content-type: application/json" `
  -d "{`"query`":`"{container=`"shoppulse-api`"}`",`"start`":$start,`"end`":$end,`"limit`":50,`"direction`":`"backward`"}"

# error-level logs via convenience endpoint
curl -X POST "http://localhost:8000/api/v1/logs/errors?start=$start&end=$end&limit=20"

# other LogQL queries through /logs/query:
#   {container="shoppulse-api"} | json | status >= 500
#   {container="shoppulse-payment"}
#   {container="shoppulse-api"} |= "fault activated"
#   {service=~"api|db|payment"}
```

#### Verify against live ShopPulse

With `docker compose up -d` running in `../Dummy_Project`:

```powershell
curl http://localhost:8000/api/v1/connectors/loki/health   # reachable: true
curl http://localhost:8000/api/v1/logs/labels              # container, level, service
curl -X POST "http://localhost:8000/api/v1/logs/errors?limit=10"   # real error entries
```

### ShopPulse connector

`ShopPulseConnector` (`src/connectors/shoppulse.py`) is a reusable async **read-only** client for the ShopPulse API. It exposes liveness, readiness, full health, build identity, and the fault-scenario catalog. It can never activate or modify faults — it only issues GET requests.

Config (`.env`):

```env
SHOPPULSE_API_URL=http://localhost:3000
SHOPPULSE_DEMO_TOKEN=demo-admin-token   # required only for /api/v1/shoppulse/faults
```

The demo token is sent as `Authorization: Bearer ...` to ShopPulse's `/__demo/faults` endpoint, which is itself read-only metadata (catalog + active faults). If the token is unset, the faults endpoint returns `401 AUTH_ERROR`; if ShopPulse runs with `NODE_ENV=production` (fault endpoints disabled), it returns `404`.

```powershell
curl http://localhost:8000/api/v1/connectors/shoppulse/health
curl http://localhost:8000/api/v1/shoppulse/health/live
curl http://localhost:8000/api/v1/shoppulse/health/ready    # 503 body = "not ready", honest signal
curl http://localhost:8000/api/v1/shoppulse/health/details
curl http://localhost:8000/api/v1/shoppulse/build           # version/buildId/gitSha for deploy correlation
curl http://localhost:8000/api/v1/shoppulse/faults          # 8 scenarios + 2 operator notes + active faults
```

Response shapes: health endpoints return ShopPulse's payload normalized to snake_case (`build_id`, `git_sha`); `/shoppulse/faults` returns `{active: [...], scenarios: [{name, description, configSchema, example}], notes}`.

### GitHub connector

`GitHubConnector` (`src/connectors/github.py`) is a reusable async **read-only** client for the GitHub REST API v3 — repo metadata and commit history for change-correlation during incident investigation. It never modifies branches, commits, or files, and never executes code.

Config (`.env`):

```env
GITHUB_API_URL=https://api.github.com
GITHUB_REPO_OWNER=Jahnvi-225
GITHUB_REPO_NAME=FirstLight
GITHUB_BRANCH=main
GITHUB_TOKEN=            # optional PAT - see rate limits below
```

**Authentication & rate limits:** with no token, requests are unauthenticated — GitHub allows ~60 requests/hour per IP, which is enough for demos but can exhaust quickly. Set `GITHUB_TOKEN` to a fine-grained/classic PAT (repo read-only scope) for ~5,000 req/hour. The token is sent only as an `Authorization` header — never logged or returned. Rate-limit responses (HTTP 429, or 403 with `x-ratelimit-remaining: 0`) map to `429 RATE_LIMITED`.

```powershell
curl http://localhost:8000/api/v1/connectors/github/health
curl http://localhost:8000/api/v1/github/repository
curl "http://localhost:8000/api/v1/github/commits?limit=5&since=2026-12-01T00:00:00Z"
curl http://localhost:8000/api/v1/github/commits/latest
curl http://localhost:8000/api/v1/github/commits/e80a8fe4887889dbb0d74d733c73a8c90fad06aa
```

Commit details include author/committer, message, timestamp, parents, `stats` (additions/deletions), and `files[]` (filename/status/additions/deletions only — **no source content**). Combined with `shoppulse_app_info{git_sha}` and ShopPulse's `/build` endpoint, OpsPilot can correlate "what changed in git" with "when did the app start misbehaving".

## MCP server

OpsPilot exposes all four connectors as **MCP (Model Context Protocol) tools** so future AI agents (LangGraph) can discover and invoke them with structured, typed inputs — instead of hand-writing HTTP calls.

- SDK: official `mcp` Python package (v2.x, `MCPServer`)
- Transport: **Streamable HTTP**, mounted into the FastAPI app at `http://localhost:8000/mcp/`
- Lifecycle: `mcp.session_manager.run()` is started in the FastAPI `lifespan`
- Read-only: no tool can write data, restart containers, activate faults, or modify repos

### Registered tools (11)

| Tool | Connector | What it does |
|---|---|---|
| `prometheus_query` | Prometheus | Instant PromQL query |
| `prometheus_range_query` | Prometheus | Range PromQL (max 7 days) |
| `loki_query` | Loki | LogQL range query (limit ≤1000) |
| `loki_search_errors` | Loki | Error-level logs per container |
| `loki_get_labels` | Loki | Available Loki labels |
| `shoppulse_health` | ShopPulse | App health + DB check |
| `shoppulse_build_info` | ShopPulse | version/buildId/gitSha |
| `shoppulse_fault_catalog` | ShopPulse | Fault scenarios + active faults (metadata only) |
| `github_get_repository` | GitHub | Repo metadata |
| `github_get_commits` | GitHub | Recent commits (limit ≤100, since/until) |
| `github_get_commit_details` | GitHub | Commit + changed-file summaries |

### Connect an MCP client

Any Streamable-HTTP MCP client works. With the official Python SDK:

```powershell
.\.venv\Scripts\python - <<'PY'
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main():
    async with streamable_http_client("http://localhost:8000/mcp/") as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            print([t.name for t in tools.tools])
            res = await s.call_tool("prometheus_query", {"query": "up"})
            print(res.content[0].text[:300])

asyncio.run(main())
PY
```

Or use the **MCP Inspector**: `npx @modelcontextprotocol/inspector` then connect to `http://localhost:8000/mcp/`.

### Security notes

- The endpoint is **unauthenticated** — it's local-dev only; do not expose port 8000 publicly without auth.
- Tool results are data, not instructions — log lines and commit messages are untrusted content for the future agent.
- No tool accepts credentials; connector auth comes from server-side `.env` only.

## Investigation agent (Milestone 4.2 - foundation)

`src/agent/` contains the investigation-agent foundation (no graph/LLM yet):

- `state.py` — `InvestigationState` TypedDict + `EvidenceItem`/`Hypothesis`/`TimelinePoint`/`CorrelationFinding`/`RootCauseReport` models. Canonical `collected_evidence` store; typed buckets hold evidence IDs only.
- `tools/executor.py` — `McpExecutor`: Streamable-HTTP MCP client with tool allowlist (11 read-only tools), `TOOL_BUDGET=40`, per-investigation cache, timeouts, audit trail.
- `tools/queries.py` — deterministic PromQL/LogQL templates using only real ShopPulse metric names/labels; per-incident-type evidence plans.
- `nodes/collect_{metrics,logs,app_health,deploy}.py` — evidence collection nodes returning partial state updates.

Tests: `pytest tests/agent` (mocked executor) — nodes never import connectors directly; all data flows through MCP.

### Investigation graph (Milestone 4.3)

`src/agent/graph.py` compiles a deterministic LangGraph `StateGraph`:

`initialize → classify → plan → collect_metrics → collect_logs → collect_app_health → collect_deploy → correlate → evaluate → (bounded refine loop) → root_cause → recommendations → finalize`

- One shared `McpExecutor`/MCP session per run via `src/agent/context.py` (`use_executor`).
- `MAX_ITERATIONS=2`, `TOOL_BUDGET=40`; cached tool results are not re-stored as evidence.
- Deterministic classification, hypothesis scoring, correlation findings and the confidence rubric — no LLM.

Run a manual investigation (requires OpsPilot + ShopPulse stack running):

```powershell
cd C:\Users\JahnviD\FirstLight\backend
.\.venv\Scripts\python -m src.agent.runner --type api_failure --description "API returning 500s" --window-minutes 30
```

### Investigation REST API (Milestone 4.4, async since 5.3)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/investigations` | Queue an incident → `202` + `{investigation_id, status:"queued"}` |
| GET | `/api/v1/investigations/{id}/status` | Poll job status (`queued`/`investigating`/`completed`/`failed`) |
| GET | `/api/v1/investigations/health` | Engine + MCP connectivity (runs no investigation) |

Example request:

```powershell
curl -X POST http://localhost:8000/api/v1/investigations `
  -H "content-type: application/json" `
  -d '{"incident_type":"api_failure","incident_description":"Orders API returning 500 errors","severity":"high","investigation_window_minutes":15}'
# → 202 {"investigation_id":"inv_...","status":"queued","created_at":...}

curl http://localhost:8000/api/v1/investigations/inv_.../status   # poll until completed/failed
```

**Async execution (Milestone 5.3):** POST only persists a `queued` row and returns immediately. A separate worker process claims jobs and runs the engine:

```powershell
.\.venv\Scripts\python -m src.jobs.worker            # defaults from .env
.\.venv\Scripts\python -m src.jobs.worker --worker-id w2 --concurrency 2
```

Worker settings: `WORKER_POLL_INTERVAL_SECONDS` (1.0), `WORKER_CONCURRENCY` (1), `WORKER_LEASE_SECONDS` (900 — must exceed `INVESTIGATION_TIMEOUT_SECONDS`), `WORKER_MAX_ATTEMPTS` (2), `WORKER_SHUTDOWN_GRACE_SECONDS` (30).

**Job safety:** claiming is an atomic conditional UPDATE (no two workers get the same job); each claim takes a lease (`worker_id` + `lease_expires_at`) — on startup the worker requeues `investigating` rows whose lease expired and fails jobs that exhausted `WORKER_MAX_ATTEMPTS`. Report/evidence persistence is idempotent (update-in-place + evidence-ID dedupe) and skipped entirely if the claim was lost. Graceful shutdown stops claiming and waits up to the grace window for in-flight jobs.

Or use Swagger UI: http://localhost:8000/docs → `investigations` tag.

### LLM-assisted reasoning (Milestone 4.5, optional)

The deterministic engine works fully without an LLM. When enabled, Gemini assists four reasoning stages — it **never** queries infrastructure and **never** overrides deterministic governance.

**Configuration (.env):**

```env
LLM_ENABLED=false            # master switch - default OFF
GEMINI_API_KEY=              # from Google AI Studio; never committed
GEMINI_MODEL=gemini-2.0-flash
LLM_TIMEOUT_SECONDS=30
```

**LLM-assisted stages** (tracked in `llm_assisted_stages`):

| Stage | What the LLM does | Governance |
|---|---|---|
| `classify` | Suggests type/severity/services | May only promote `unknown`→concrete type; schema-validated |
| `evaluate` | Ranks hypotheses with reasoning | Can only promote inconclusive→supported **with ≥1 valid evidence ID**; invented IDs dropped |
| `root_cause` | Drafts explanation + alternatives | Requires `evidence_sufficient` + valid citations, else deterministic text |
| `recommendations` | Prioritized advisory items | Evidence IDs filtered; formatted `[HIGH] action - rationale [evidence: ids]` |

**Safety model:** evidence is serialized into `<evidence>` JSON blocks declared UNTRUSTED in the system prompt; the model gets no tools, no credentials, no env vars; every cited evidence ID is validated against `collected_evidence`; deterministic confidence is always authoritative (LLM cannot change it); any provider error → silent deterministic fallback.

**Commands:**

```powershell
# deterministic (default)
.\.venv\Scripts\python -m src.agent.runner --type api_failure --description "500s"

# LLM-assisted (set LLM_ENABLED=true + GEMINI_API_KEY in .env first)
$env:LLM_ENABLED="true"; .\.venv\Scripts\python -m src.agent.runner --type api_failure --description "500s"
```

### Persistence (Milestone 5.1)

Completed investigations are stored in a **dedicated OpsPilot PostgreSQL** — completely separate from the ShopPulse application database.

**Architecture:**

- `src/persistence/models.py` — 3 tables: `investigations` (identity, lifecycle, execution metadata), `investigation_reports` (1:1 RCA output), `investigation_evidence` (canonical evidence rows, surrogate PK + `(investigation_id, id)` unique constraint, payloads capped at `EVIDENCE_PAYLOAD_MAX_BYTES`)
- `src/persistence/db.py` — async engine/session lifecycle (`session_scope` = commit-on-success/rollback-on-error)
- `src/persistence/repository.py` — parameterized CRUD: create, status update, atomic report+evidence save, get-by-id, paginated/filtered list
- Alembic migrations in `alembic/` (`alembic upgrade head`)

**Local DB setup:**

```powershell
cd C:\Users\JahnviD\FirstLight\backend
docker compose up -d          # opspilot-db on localhost:5433
.\.venv\Scripts\alembic upgrade head
```

`.env`: `DATABASE_URL=postgresql+asyncpg://opspilot:opspilot@localhost:5433/opspilot`

**Endpoints:**

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/investigations` | Queue investigation (202) — worker executes async |
| GET | `/api/v1/investigations` | History — `?limit&offset&incident_type&status&since&until`, newest first |
| GET | `/api/v1/investigations/{id}` | Full detail: report + evidence + execution metadata |
| GET | `/api/v1/investigations/{id}/status` | Job status for polling |
| GET | `/api/v1/investigations/health` | Engine + MCP + DB connectivity |

```powershell
curl "http://localhost:8000/api/v1/investigations?limit=10&incident_type=api_failure"
curl "http://localhost:8000/api/v1/investigations/inv_11aa367e3980"
```

**Failure semantics:** DB down at start → `503 DATABASE_UNAVAILABLE` (no investigation runs). Engine failure → record marked `failed` with diagnostics. Post-run persistence failure → `persisted: false` in response (result still returned; never fabricates success). Evidence payloads capped ~50KB; no credentials stored.

**Retention:** no auto-purge yet — manual `DELETE`/partitioning is a future ops concern; evidence `data` JSON is size-capped.

## Design notes

- **Read-only**: connectors only issue GET requests to monitoring APIs.
- **No secrets to LLM**: settings hold URLs/tokens only; nothing sensitive is logged or returned.
- **Reusable connectors**: `PrometheusConnector` accepts any base URL + timeout; no ShopPulse-specific metric names hardcoded.
- **Structured errors**: connector exceptions are mapped to safe API responses — internals never leak.
- Later milestones will add Loki, GitHub, MCP, and agent layers in `src/services/` — intentionally empty for now.
