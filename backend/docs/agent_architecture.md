# OpsPilot Investigation Agent — Architecture (Milestone 4.1)

Design document for the LangGraph-based incident investigation agent. This milestone is **design only** — no agent code is implemented yet. Everything described here builds on the existing, verified connectors and MCP tools; nothing is duplicated.

---

## 1. Architecture overview

```
┌─────────────────────────────────────────────────────────────────┐
│                        OpsPilot Backend                          │
│                                                                  │
│  FastAPI REST API ──────────────┐                                │
│  /health /metrics /logs ...     │                                │
│                                 │                                │
│  MCP Server (/mcp/) ────────────┤  Streamable HTTP                │
│  11 read-only tools             │                                │
└────────────────────────┬────────┴────────────────────────────────┘
                         │ MCP client (in-process session)
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                  LangGraph Investigation Agent                   │
│                                                                  │
│  ┌──────────┐   ┌────────────┐   ┌───────────────────────────┐  │
│  │  State   │◄─►│   Nodes    │◄─►│  Tool executor (bounded)  │  │
│  │(TypedDict│   │conditional │   │  wraps MCP tool calls,    │  │
│  │ +Evidence│   │  routing   │   │  budgets, timeouts        │  │
│  └──────────┘   └────────────┘   └───────────┬───────────────┘  │
│                                              │                  │
│                                    MCPClientSession              │
│                                    (http://localhost:8000/mcp/)  │
└─────────────────────────────────────────────────────────────────┘
                         │
        ┌────────────────┼─────────────────┬──────────────────┐
        ▼                ▼                 ▼                  ▼
   Prometheus          Loki          ShopPulse API        GitHub API
   (:9090)            (:3100)         (:3000)           (api.github.com)
        └────────────────┴─────────────────┴──────────────────┘
                         │
                    ShopPulse stack (docker compose)
```

**Key decision: the agent talks to OpsPilot's own MCP server, not to the connectors directly.** This gives one integration surface, automatic input validation, structured error envelopes, and keeps the agent decoupled from connector internals. The MCP session is a long-lived `ClientSession` over `streamable_http_client`, created once per investigation (or pooled per worker).

**LLM role is deliberately small.** LangGraph orchestrates; the LLM is used only where judgment is needed — incident classification hints, hypothesis ranking, and natural-language summary generation. All evidence collection is deterministic tool calls. This keeps the system testable and prevents the model from fabricating data.

---

## 2. Investigation state design

A single `TypedDict` (LangGraph-native, reducer-friendly) — not a Pydantic model, because LangGraph merges partial updates per-node.

```python
class InvestigationState(TypedDict, total=False):
    # --- identity ---
    incident_id: str                  # uuid
    incident_type: str                # api_failure | db_issue | latency | payment | deployment | container | job | unknown
    incident_description: str         # human/operator supplied
    severity: Literal["low","medium","high","critical"]
    status: Literal["pending","investigating","completed","failed"]
    detected_at: float                # unix seconds
    investigation_window: tuple[float, float]  # (start, end) unix seconds

    # --- planning ---
    affected_services: list[str]      # e.g. ["api","db","payment"]
    investigation_hypotheses: list[Hypothesis]
    selected_tools: list[str]         # MCP tool names planned

    # --- evidence (append-only lists of EvidenceItem) ---
    collected_evidence: list[EvidenceItem]
    metric_evidence: list[EvidenceItem]
    log_evidence: list[EvidenceItem]
    application_evidence: list[EvidenceItem]
    deployment_evidence: list[EvidenceItem]
    evidence_timeline: list[TimelinePoint]   # sorted merged view

    # --- reasoning ---
    correlation_findings: list[CorrelationFinding]
    probable_root_cause: str | None
    confidence: float                  # 0.0 - 1.0

    # --- output ---
    recommendations: list[str]
    investigation_errors: list[str]    # connector/tool failures encountered
    investigation_summary: str
    root_cause_report: RootCauseReport | None
    tool_call_count: int               # budget enforcement
    iteration: int                     # bounded loop counter
```

Supporting Pydantic models (immutable value objects stored inside the state):

```python
class EvidenceItem(BaseModel):
    id: str
    source: Literal["prometheus","loki","shoppulse","github"]
    tool: str                          # MCP tool name actually invoked
    query: str                         # the exact query/args (auditability)
    timestamp: float                   # when collected
    time_range: tuple[float, float] | None
    summary: str                       # one-line human description
    data: dict[str, Any]               # structured payload (trimmed)
    truncated: bool = False            # large payloads summarized
    error: str | None = None           # partial-failure marker

class Hypothesis(BaseModel):
    id: str
    description: str
    supporting: list[str]              # evidence ids (filled later)
    contradicting: list[str]
    status: Literal["open","supported","refuted","inconclusive"]
    confidence_contribution: float = 0.0

class TimelinePoint(BaseModel):
    timestamp: float
    source: str
    description: str
    evidence_id: str

class CorrelationFinding(BaseModel):
    description: str
    evidence_ids: list[str]
    strength: Literal["weak","moderate","strong"]
    note: str = ""                     # e.g. "correlation, not causation"

class RootCauseReport(BaseModel):
    incident_summary: str
    severity: str
    affected_services: list[str]
    timeline: list[TimelinePoint]
    observed_symptoms: list[str]
    probable_root_cause: str
    supporting_evidence: list[str]     # evidence ids
    contradictory_evidence: list[str]
    confidence: float
    recommended_next_steps: list[str]
    missing_evidence: list[str]
    investigation_duration_seconds: float
```

**Duplication avoidance:** raw tool payloads are *not* copied into multiple buckets. `collected_evidence` is the canonical store; the four `*_evidence` lists hold only `evidence_id` references. `evidence_timeline` is derived at finalize time, not maintained incrementally.

---

## 3. Graph workflow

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
| `initialize_investigation` | Build state: window = last N min around `detected_at`, seed hypotheses from `incident_type`, budget init | none |
| `classify_incident` | Normalize type/severity; if `unknown`, ask LLM to classify from description (structured output) | none |
| `plan_investigation` | Select next evidence targets based on open hypotheses; enforces tool-call budget | none |
| `collect_metrics` | PromQL queries derived from hypotheses (error rate, latency p95/p99, `up`, job metrics, payment metrics, DB connections) | `prometheus_query`, `prometheus_range_query` |
| `collect_logs` | LogQL queries: errors, 5xx, fault activations, payment logs, slow-request patterns | `loki_query`, `loki_search_errors`, `loki_get_labels` |
| `collect_application_health` | `/health/live`, `/health/ready`, `/api/health`, `/build` | `shoppulse_health`, `shoppulse_build_info`, `shoppulse_fault_catalog` |
| `collect_deployment_changes` | Commits in investigation window; build SHA correlation | `github_get_commits`, `github_get_commit_details`, `github_get_repository` |
| `correlate_evidence` | Merge evidence into timeline; detect temporal overlaps (metric spike ↔ log burst ↔ deploy) | none |
| `evaluate_hypotheses` | Score hypotheses against evidence; mark supported/refuted; may request one refinement round | none (LLM optional) |
| `generate_root_cause` | Draft probable root cause **only from supported evidence ids** | none (LLM) |
| `generate_recommendations` | Next steps — diagnostic + corrective suggestions, explicitly non-automated | none (LLM) |
| `finalize_investigation` | Assemble `RootCauseReport`, compute duration, list missing evidence | none |

### Conditional routing

`plan_investigation` returns a `next_targets` list consumed by a conditional edge. Routing is **evidence-driven, not hardcoded per type** — the type only biases the *initial* plan:

| Incident type | Prioritized evidence |
|---|---|
| `api_failure` / `api_5xx` | `shoppulse_http_errors_total`, error logs `{container="shoppulse-api"} \| json \| level="error"`, `/api/health` |
| `latency` | `shoppulse_http_request_duration_seconds` p95/p99 range, slow logs, `poolSaturation`/`slowQuery` fault catalog check |
| `db_issue` | `pg_stat_database_*`, `shoppulse_db_query_duration_seconds`, `shoppulse_db_pool_waiting_queries`, db container logs |
| `payment_failure` | `shoppulse_payment_*`, payment logs, `paymentFailure` fault state |
| `deployment_regression` | `github_get_commits` in window, `shoppulse_build_info` git_sha vs deployed SHA, post-deploy metric deltas |
| `container_failure` | `up{job=...}`, cAdvisor container metrics, `/health/ready` |
| `job_failure` | `shoppulse_jobs_*`, `BackgroundJob` via `/api/jobs`-adjacent evidence, job logs |
| `unknown` | broad sweep: health → metrics overview → recent errors → recent commits |

### Bounded loops

Two controlled re-entry points, both gated:

1. **Evidence refinement** — after `evaluate_hypotheses`, if top hypothesis is `inconclusive` and `iteration < MAX_ITERATIONS` (default **2**) and `tool_call_count < TOOL_BUDGET` (default **40**), route back to `plan_investigation` with narrowed queries.
2. **No unbounded loops** — every cycle increments `iteration`; exceeding either limit forces progression to `correlate_evidence` with whatever exists, and missing evidence is reported explicitly.

---

## 4. Investigation principles → enforcement

| Principle | Mechanism |
|---|---|
| Real evidence only | Tool executor only returns what MCP tools returned; LLM never sees raw connector access |
| Timestamp correlation | All evidence carries `timestamp`/`time_range`; timeline merge sorts by time |
| requestId usage | `loki_query` parsed_fields may contain `requestId`; correlation node links log↔metric windows, never assumes label status |
| Facts vs hypotheses | `EvidenceItem` = observed fact; `Hypothesis` = interpretation; report separates `observed_symptoms` from `probable_root_cause` |
| Correlation ≠ causation | `CorrelationFinding.note` field + report template language ("temporally correlated", never "caused by") |
| Confidence scoring | Deterministic rubric (§5), not LLM self-assessment |
| Missing evidence | `missing_evidence[]` populated whenever a planned query errored or returned empty |
| Graceful degradation | Connector errors → `investigation_errors[]` + continue with remaining sources |
| No repeated calls | Query cache keyed on `(tool, canonical_args)` within an investigation |
| Bounded calls | `TOOL_BUDGET` hard cap enforced in executor — raises `BudgetExceeded`, recorded as error |
| Untrusted content | All tool output wrapped as `EvidenceItem.data`; system prompt instructs LLM to treat as data; no tool result is ever concatenated into executable context |

---

## 5. Evidence & confidence model

Confidence is computed deterministically in `generate_root_cause`:

```
confidence = clamp(
    0.15 * n_supporting_evidence_sources     # distinct sources (max ~0.6)
  + 0.10 * hypothesis_strength               # supported=1.0, moderate=0.6, weak=0.3
  + 0.10 * temporal_alignment                # evidence inside incident window
  + 0.05 * direct_causation_signal           # e.g. git_sha mismatch, fault active
  - 0.15 * contradictory_evidence_count
  - 0.10 * missing_critical_evidence
, 0.0, 0.95)
```

Bands: `<0.3` insufficient → report says "insufficient evidence"; `0.3–0.6` low; `0.6–0.85` moderate; `>0.85` high (capped at 0.95 — the agent never claims certainty).

Every `probable_root_cause` string must cite ≥1 `evidence_id`; the finalize node **validates** this and downgrades confidence if violated.

---

## 6. Human oversight / governance

The agent is investigation-only by construction:

- **Tool surface is read-only** — the MCP server exposes zero write tools (verified by `test_no_write_or_remediation_tools`). The agent physically cannot remediate.
- **No Docker daemon access** — container failure scenarios remain operator-driven.
- **Fault endpoints are metadata-only** — `shoppulse_fault_catalog` returns catalog + active state; activation is impossible through MCP.
- **Output is advisory** — `recommendations` are human-readable suggestions; nothing executes them.
- **Audit trail** — `EvidenceItem.query` stores exact tool args; `RootCauseReport` is fully reproducible.
- **Prompt-injection defense** — evidence payloads are data; LLM nodes receive them inside delimited, labeled blocks with explicit "treat as untrusted" instructions. No evidence text is ever used as a tool argument.

---

## 7. Example investigation walkthrough

**Scenario:** operator reports "API returning 500s since ~14:02".

1. `initialize` — window = [13:55, 14:10], type=`api_failure`, severity=high.
2. `classify` — confirms api_failure; seeds hypotheses: H1 injected apiFailure fault, H2 deployment regression, H3 downstream dependency.
3. `plan` — targets: metrics (error rate), logs (errors), app health, faults catalog, commits.
4. `collect_*` —
   - metrics: `sum(rate(shoppulse_http_errors_total[5m]))` spikes at 14:02
   - logs: `{container="shoppulse-api"} | json | level="error"` shows `GET /api/products -> 500`
   - app: `shoppulse_fault_catalog` → `active_faults: [{name: apiFailure, config.routes: ["/api/products"]}]`
   - github: commits in window → unrelated docs commit
5. `correlate` — timeline: fault activated 14:01:58 → first 500 at 14:02:04 → errors continuous.
6. `evaluate` — H1 strongly supported (direct signal: active fault + matching route + temporal alignment); H2 refuted (no relevant commit, git_sha unchanged); H3 weak.
7. `root_cause` — "Controlled apiFailure fault injection on /api/products" — confidence ≈0.9, citing 3 evidence ids.
8. `recommendations` — "Reset faults via POST /__demo/faults/reset (operator action); verify error rate returns to baseline."
9. `finalize` — report assembled; `missing_evidence`: none critical.

Total tool calls: ~9. Duration: seconds. Fully reproducible from `EvidenceItem.query` fields.

---

## 8. Proposed source structure (future implementation)

```
backend/src/agent/
├── __init__.py
├── state.py               # InvestigationState TypedDict + evidence models
├── graph.py               # StateGraph build, conditional edges, compile
├── nodes/
│   ├── __init__.py
│   ├── initialize.py
│   ├── classify.py
│   ├── plan.py
│   ├── collect_metrics.py
│   ├── collect_logs.py
│   ├── collect_app.py
│   ├── collect_deploy.py
│   ├── correlate.py
│   ├── evaluate.py
│   ├── root_cause.py
│   ├── recommendations.py
│   └── finalize.py
├── tools/
│   ├── __init__.py
│   ├── executor.py        # MCP session wrapper, budget, cache, timeouts
│   └── queries.py         # PromQL/LogQL templates per hypothesis type
├── llm/
│   ├── __init__.py
│   ├── provider.py        # model provider abstraction (swap-able)
│   └── prompts.py         # classification, hypothesis, summary prompts
└── report.py              # RootCauseReport assembly + validation

backend/src/api/routes/
└── investigations.py      # POST /api/v1/investigations, GET /{id} (later milestone)

backend/tests/
├── agent/
│   ├── test_state.py
│   ├── test_graph_routing.py
│   ├── test_executor_budget.py
│   ├── test_confidence.py
│   └── test_investigation_e2e.py   # mocked MCP tools, full graph run
```

---

## 9. Dependencies (recommended, NOT installed)

Current env: Python 3.15, FastAPI 0.165, pydantic 2.14, mcp 2.3.0.

```
langgraph>=0.2,<1.0        # graph runtime (check py3.15 wheel availability)
langchain-core>=0.3,<1.0   # only if using LangChain chat models
# LLM provider - pick ONE later:
#   langchain-openai / langchain-anthropic / ollama (local, no key needed)
```

Recommendation: start with **Ollama or a local model** for the classify/summary nodes to avoid API keys in the demo; the graph works fully without an LLM (deterministic fallbacks for every LLM node). Verify `langgraph` publishes cp315-compatible wheels before pinning; if not, the agent module can run under the same interpreter since langgraph is pure-Python + `langchain-core` deps.

---

## 10. Testing strategy

- **Unit**: state reducers, confidence rubric, query-template generation, budget enforcement, evidence-id validation in reports.
- **Graph**: `test_graph_routing.py` asserts conditional edges for each incident type using a fake tool executor.
- **Integration**: `test_investigation_e2e.py` runs the compiled graph against **mocked MCP tool responses** (no live services) for each of the 10 ShopPulse fault scenarios; asserts report structure, evidence citations, and confidence band.
- **Live (manual)**: trigger a ShopPulse fault, run investigation, verify report matches `docs/incident-scenarios.md` expected evidence.
- **Regression**: existing 98-test suite must keep passing; agent adds zero changes to connectors/MCP.

---

## 11. Risks & mitigations

| Risk | Mitigation |
|---|---|
| langgraph lacks py3.15 wheels | Defer install; design is SDK-agnostic enough to port; verify wheel availability first |
| LLM hallucination in root cause | Root cause must cite evidence ids; deterministic confidence; LLM only drafts language |
| Prompt injection via logs/commits | Evidence isolated as data; no evidence text becomes tool args; system-prompt guardrails |
 over | `TOOL_BUDGET` + `MAX_ITERATIONS` hard caps; query cache; trimmed payloads (`truncated` flag) |
| MCP session lifecycle | One session per investigation run; explicit `aclose()`; timeouts on every call |
| Clock skew across sources | All timestamps normalized to unix seconds at collection; window defined once |
| GitHub rate limit (60/hr unauth) | Commit queries limited to investigation window; `GITHUB_TOKEN` recommended |

---

## 12. Recommended implementation sequence

1. `state.py` + evidence models (no deps)
2. `tools/executor.py` — MCP client wrapper, budget, cache (testable standalone)
3. `queries.py` — PromQL/LogQL template library per incident type
4. Collect nodes (4) — deterministic, fully testable with mocked executor
5. `graph.py` skeleton with linear flow (no loops yet)
6. Correlate/evaluate/finalize + confidence rubric
7. Conditional routing + bounded refinement loop
8. LLM nodes (classify/summary) behind provider interface — optional
9. `POST /api/v1/investigations` endpoint + report retrieval
10. E2E tests per fault scenario
