# FirstLight Investigation Agent — Architecture (as built)

Reference for the LangGraph-based incident investigation engine. Sections 1–6 describe the graph design; sections 7+ document the **current** implementation, including the project-agnostic layer added after the initial ShopPulse-only milestone.

---

## 1. Architecture overview

```
┌─────────────────────────────────────────────────────────────────┐
│                        FirstLight Backend                       │
│                                                                 │
│  FastAPI REST API ──────────────┐                               │
│  auth / projects / investigations                               │
│                                 │                               │
│  MCP Server (/mcp/) ────────────┤  Streamable HTTP              │
│  read-only tools                │                               │
└────────────────────────┬────────┴───────────────────────────────┘
                         │ MCP client (in-process session)
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                  LangGraph Investigation Agent                   │
│                                                                  │
│  runner.run_investigation(payload)                              │
│    → resolve_project_config(project_id)  (per-project connectors)│
│    → mint signed context JWT → McpExecutor (X-OpsPilot-Context) │
│    → inject state.project_context                               │
│                                                                  │
│  ┌──────────┐   ┌────────────┐   ┌───────────────────────────┐  │
│  │  State   │◄─►│   Nodes    │◄─►│  Tool executor (bounded)  │  │
│  │(TypedDict│   │conditional │   │  budgets, timeouts, cache │  │
│  │ +Evidence│   │  routing   │   └───────────┬───────────────┘  │
│  └──────────┘   └────────────┘               │                  │
│                                    MCPClientSession              │
│                                    (http://localhost:8000/mcp/)  │
└─────────────────────────────────────────────────────────────────┘
                         │
        ┌────────────────┼─────────────────┬──────────────────┐
        ▼                ▼                 ▼                  ▼
   Prometheus          Loki          App health API       GitHub API
   (per-project)     (per-project)   (per-project)       (per-project)
```

**Key decisions:**

- **The agent talks to FirstLight's own MCP server**, not connectors directly — one integration surface, input validation, structured errors, decoupling.
- **Connectors are resolved per project.** `project_config.py` builds connector config from the project's saved integrations; a signed context token scopes every MCP call. No env-global fallthrough inside project-scoped runs.
- **LLM role is deliberately small.** LangGraph orchestrates; the LLM assists classification, hypothesis suggestions, evaluation narration, and summary — all optional (`LLM_ENABLED`). Deterministic rules remain authoritative.

---

## 2. Graph workflow

```mermaid
flowchart TD
    START([incident input]) --> INIT[initialize_investigation]
    INIT --> CLASSIFY[classify_incident]
    CLASSIFY --> PLAN[plan_investigation]

    PLAN -->|route by incident_type| M[collect_metrics]
    PLAN -->|route by incident_type| L[collect_logs]
    PLAN -->|route by incident_type| A[collect_application_health]
    PLAN -->|route by incident_type| D[collect_deployment_changes]

    M --> JOIN((join))
    L --> JOIN
    A --> JOIN
    D --> JOIN

    JOIN --> CHECK{budget &<br/>evidence sufficient?}
    CHECK -->|iterate ≤ N| PLAN2[plan_investigation<br/>refine hypotheses]
    PLAN2 --> M
    CHECK -->|done| CORR[correlate_evidence]

    CORR --> EVAL[evaluate_hypotheses]
    EVAL -->|gaps remain & budget left| PLAN3[plan_investigation]
    PLAN3 --> M
    EVAL -->|sufficient| ROOT[generate_root_cause]
    ROOT --> REC[generate_recommendations]
    REC --> FINAL[finalize_investigation]
    FINAL --> END([RootCauseReport])

    M -.->|connector error| ERR[investigation_errors += msg]
    L -.-> ERR
    A -.-> ERR
    D -.-> ERR
    ERR --> JOIN
```

### Node responsibilities

| Node | Responsibility | Tools used |
|---|---|---|
| `initialize_investigation` | Window around `detected_at`, seed hypotheses (templates + optional LLM), budget init, inject `project_context` | none |
| `classify_incident` | Normalize type/severity; `auto` triggers template-based detection; optional LLM classification/suggestions | none (LLM optional) |
| `plan_investigation` | Select next evidence targets from open hypotheses **and project capabilities**; enforces tool-call budget | none |
| `collect_metrics` | Capability-driven PromQL: universal probes (`up`, series count) + mapped capability queries | `prometheus_query`, `prometheus_query_range` |
| `collect_logs` | LogQL: configured error patterns + universal scans | `loki_query`, `loki_search_errors`, `loki_get_labels` |
| `collect_application_health` | Project health endpoint; ShopPulse profile adds fault catalog/build info | `app_health_check`, `shoppulse_*` (profile-gated) |
| `collect_deployment_changes` | Commits in window; build SHA correlation when available | `github_get_commits`, `github_get_commit_details`, `github_get_repository` |
| `correlate_evidence` | Merge evidence into timeline; temporal overlap detection | none |
| `evaluate_hypotheses` | Deterministic scoring — capability signals first, metric-name signals as fallback; optional validated LLM assessment | none (LLM optional) |
| `generate_root_cause` | Draft probable root cause **only from supported evidence ids** | none (LLM) |
| `generate_recommendations` | Diagnostic + corrective suggestions, explicitly non-automated | none (LLM) |
| `finalize_investigation` | Assemble report, compute duration, list missing evidence | none |

### Conditional routing

Routing is evidence-driven; incident type biases the initial plan. Two profile paths exist:

- **`shoppulse` profile** — built-in metric mappings (`SHOPPULSE_METRIC_MAPPINGS`) plus ShopPulse-only tools (fault catalog, build info). Metric names like `shoppulse_http_errors_total` resolve through the capability layer.
- **`generic` profile** — no built-in app assumptions. Always-on universal probes: `up` targets, series discovery, Loki error-pattern scans, health check, GitHub commits. Capability queries are emitted **only** for capabilities the project maps via `context.metrics.mappings` — unmapped capabilities are omitted, never treated as zero/healthy.

### Bounded loops

Two controlled re-entry points, both gated:

1. **Evidence refinement** — after `evaluate_hypotheses`, if top hypothesis is `inconclusive` and `iteration < MAX_ITERATIONS` (default **2**) and `tool_call_count < TOOL_BUDGET` (default **40**), route back to `plan_investigation` with narrowed queries.
2. **No unbounded loops** — every cycle increments `iteration`; exceeding either limit forces progression with whatever exists, and missing evidence is reported explicitly.

---

## 3. Investigation principles → enforcement

| Principle | Mechanism |
|---|---|
| Real evidence only | Tool executor only returns what MCP tools returned; LLM never sees raw connector access |
| Timestamp correlation | All evidence carries `timestamp`/`time_range`; timeline merge sorts by time |
| requestId usage | `loki_query` parsed_fields may contain `requestId`; correlation links log↔metric windows, never assumes label status |
| Facts vs hypotheses | `EvidenceItem` = observed fact; `Hypothesis` = interpretation; report separates `observed_symptoms` from `probable_root_cause` |
| Correlation ≠ causation | `CorrelationFinding.note` + report language ("temporally correlated", never "caused by") |
| Confidence scoring | Deterministic rubric (§4), not LLM self-assessment |
| Missing evidence | `missing_evidence[]` populated whenever a planned query errored or returned empty |
| Graceful degradation | Connector errors → `investigation_errors[]` + continue with remaining sources |
| No repeated calls | Query cache keyed on `(tool, canonical_args)` within an investigation |
| Bounded calls | `TOOL_BUDGET` hard cap enforced in executor |
| Untrusted content | All tool output wrapped as `EvidenceItem.data`; evidence treated as data, never tool arguments |
| Project isolation | Per-project connector resolution + signed context token; ownership enforced on every project/investigation API |

---

## 4. Evidence & confidence model

### Standard Evidence Model

Every `EvidenceItem` carries provenance and normalization fields (additive, backward-compatible):

- `evidence_type`: `metric | log | health | change | deployment | state | other`
- `capability`: standard concept tag (e.g. `http_request_latency`) when collected via a mapped query
- `service`, `observation`: normalized value/unit/status extracted at the collector boundary (`nodes/common.py`)
- `collection_status`: `success | empty | error` — empty Prometheus/Loki results are marked `empty`, **never** treated as healthy
- `project_id`: owning project for persistence-level isolation
- Non-finite values (NaN/Infinity from e.g. `histogram_quantile` on empty buckets) are stripped before JSON persistence

### Confidence

Deterministic rubric in `generate_root_cause`:

```
confidence = clamp(
    0.15 * n_supporting_evidence_sources
  + 0.10 * hypothesis_strength
  + 0.10 * temporal_alignment
  + 0.05 * direct_causation_signal
  - 0.15 * contradictory_evidence_count
  - 0.10 * missing_critical_evidence
, 0.0, 0.95)
```

Bands: `<0.3` insufficient → "insufficient evidence"; `0.3–0.6` low; `0.6–0.85` moderate; `>0.85` high (capped — the agent never claims certainty). Every `probable_root_cause` must cite ≥1 `evidence_id`; finalize validates this.

### Deterministic evaluation

`evaluate.py` scores hypotheses via rule functions (`_signals_fault`, `_signals_deploy`, `_signals_db`, `_signals_payment`, `_signals_http_error`, `_signals_container`, `_signals_job`, `_signals_latency`, `_signals_generic`). Each checks **capability-tagged evidence first** (`_capability_signal`), falling back to legacy `shoppulse_*` metric-name matching — so scoring works for any project with mappings, with zero regression for ShopPulse. The generic catch-all requires `support >= 3` (vs 2 for type-specific rules) so weak ambient signals can't manufacture a root cause. `_signals_http_error` was added after a live bug: HTTP 5xx hypotheses previously fell through to the generic evaluator (max support 2 < threshold 3) and every `api_failure`/`api_5xx` investigation ended `undetermined` despite clear error-rate evidence.

---

## 5. Project context & capability layer

### Project profiles

- **`shoppulse`** — seeded/special projects only. Built-in capability→PromQL mappings, ShopPulse tools, fault-injection hypothesis templates.
- **`generic`** — default for all user-created projects. Universal probes only until `context.metrics.mappings` supplies PromQL per capability.

The profile selector is intentionally absent from the project wizard; `profile` remains an API/backend field for seeded projects and is not displayed in the UI.

### Automatic metric discovery

`POST /api/v1/projects/{id}/detect-metrics` (`services/metric_discovery.py`) reads the project's Prometheus metric catalog (`/api/v1/label/__name__/values`), classifies metric names into standard capabilities via ordered naming rules (histograms → `histogram_quantile`, counters → `rate`, gauges → `sum`), generates the PromQL, and merges mappings into `context.metrics.mappings`. User-supplied mappings always win. The project wizard exposes this as an **Auto-detect** button — no PromQL knowledge required.

### Project context (`projects.context` JSON)

Resolved once per investigation by `project_config.py` and injected into `state.project_context`:

```json
{
  "architecture": {"language": "typescript", "framework": "express", "databases": ["postgresql"]},
  "metrics": {"mappings": {
    "http_request_latency": {"queries": [{"name": "p95", "instant": "histogram_quantile(...)"}]}
  }},
  "logs": {"format": "json", "severity_field": "level"},
  "investigation": {...}
}
```

Project mappings **override** profile defaults. Standard capabilities: `http_request_rate`, `http_error_rate`, `http_request_latency`, `database_query_duration`, `database_connection_pressure`, `cpu_utilization`, `memory_utilization`, `network_utilization`, `background_job_failures`, `background_job_duration`, `payment_request_rate`, `payment_failure_rate` (+ container/job variants).

### Hybrid hypothesis engine

`src/agent/hypotheses/templates.py` — 27 deterministic templates across 9 categories (application failures, HTTP errors/latency, database, infrastructure, deployment regressions, external dependencies, background jobs, ShopPulse fault injection). Every template declares `required_sources` + `required_capabilities`; ungated hypotheses are never seeded. Optional LLM suggestions are schema-validated, deduplicated, capped at 5, carry `llm_reasoning` provenance, and **cannot declare support** — deterministic evaluation remains authoritative.

---

## 6. Human oversight / governance

- **Read-only tool surface** — zero write/remediation tools exist.
- **Per-project connector scoping** — signed context JWT per investigation; MCP middleware resolves connectors from context, not globals.
- **Admin gating** — the legacy env-global ShopPulse target (project-less investigations + `/metrics`, `/logs`, `/shoppulse`, `/github` REST routers) requires `admin_emails`; project-scoped paths are available to all users.
- **Ownership isolation** — investigations list/detail/status filter by project ownership; cross-user access returns 404.
- **Output is advisory** — recommendations are suggestions; nothing executes them.
- **Audit trail** — `EvidenceItem.query` stores exact tool args; reports are fully reproducible.
- **Prompt-injection defense** — evidence payloads are data; never concatenated into executable context.

---

## 7. Source structure (as built)

```
backend/src/agent/
├── __init__.py
├── state.py               # InvestigationState + EvidenceItem/Hypothesis models
├── context.py             # contextvars: executor + LLM provider per run
├── graph.py               # StateGraph build, conditional edges, compile
├── runner.py              # run_investigation(): project config → context JWT → graph
├── nodes/
│   ├── initialize.py  classify.py  plan.py
│   ├── collect_metrics.py  collect_logs.py  collect_app.py  collect_deploy.py
│   ├── correlate.py  evaluate.py  root_cause.py
│   ├── recommendations.py  finalize.py  common.py   # evidence normalization
├── tools/
│   ├── executor.py        # MCP session wrapper, budget, cache, timeouts
│   └── queries.py         # capability registry, PromQL/LogQL resolution
├── hypotheses/
│   ├── __init__.py
│   └── templates.py       # deterministic hypothesis template library
├── llm/
│   ├── provider.py  factory.py  assist.py  prompts.py  schemas.py
│   ├── gemini_provider.py  disabled_provider.py
└── report.py              # RootCauseReport assembly + validation

backend/src/services/
├── project_config.py      # Project Context Resolver (connectors + context)
└── metric_discovery.py    # Prometheus catalog → capability mappings

backend/src/api/routes/
├── auth.py  projects.py  investigations.py
│   # projects.py also serves: POST /{id}/detect-metrics,
│   # GET /{id}/metrics/query-range (project-scoped PromQL for dashboard charts)
├── metrics.py  logs.py  shoppulse.py  github.py   # legacy env-global, admin-gated
└── health.py

backend/src/api/deps.py    # get_current_user, get_optional_user, require_admin
backend/src/persistence/   # models, repository, db (SQLAlchemy async + Alembic)
backend/tests/             # agent/, api/, jobs/, persistence/ + conftest admin override
```

---

## 8. Dependencies (installed)

```
langgraph>=0.6,<1.0        # graph runtime — INSTALLED (0.6.x)
langchain-core              # transitive dep of langgraph; no LangChain chat models used
# LLM provider: custom abstraction in src/agent/llm/ (Gemini today, swappable)
```

The LLM layer is a thin provider interface (`generate_or_none` + structured-output schemas) — not LangChain chat models. `LLM_ENABLED=false` yields a fully deterministic engine.

---

## 9. Testing strategy

- **Unit**: state reducers, confidence rubric, capability resolution, template gating, budget enforcement, evidence-id validation.
- **Graph**: routing assertions per incident type with a fake executor; ShopPulse fault-scenario graph tests.
- **API**: auth flows, project CRUD/isolation, investigation queue contract, admin gating (conftest overrides `require_admin` for connector tests).
- **Integration**: full suite `pytest` (296 tests); live manual runs against the dockerized ShopPulse stack.
- **Regression**: connector/MCP layers unchanged by agent work.

---

## 10. Risks & mitigations

| Risk | Mitigation |
|---|---|
| LLM hallucination in root cause | Evidence-id citation required; deterministic confidence; LLM only drafts language and cannot promote without valid citations |
| Prompt injection via logs/commits | Evidence isolated as data; no evidence text becomes tool args |
| Tool budget exhaustion | `TOOL_BUDGET` + `MAX_ITERATIONS` hard caps; query cache; `truncated` payloads |
| MCP session lifecycle | One session per run; explicit `aclose()`; per-call timeouts |
| Clock skew | Unix-second normalization at collection; window defined once |
| GitHub rate limit | Window-scoped queries; `GITHUB_TOKEN` recommended |
| Generic projects with no mappings produce thin evidence | Honest `empty`/`insufficient` reporting; wizard exposes capability-mapping JSON; unmapped capabilities never fake-zero |
| NaN breaking JSON persistence | Non-finite observation values stripped in `nodes/common.py` |

---

## 11. Implementation status

All milestones shipped: graph engine, bounded loops, deterministic+LLM hybrid hypotheses, standard evidence model, project context/capability layer, project-scoped REST + MCP isolation, multi-user auth, admin-gated legacy target, async worker queue, persistence (Supabase Postgres via Alembic — no local DB fallback), automatic metric discovery (`detect-metrics`), project-scoped dashboard charts (`query-range` + capability charts). Remaining known gaps: fully generic evaluation scenarios beyond capability signals; Loki/GitHub evidence is collected but scoring weights remain Prometheus-centric.
