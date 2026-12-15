"""evaluate_hypotheses node - deterministic hypothesis scoring.

Rules map hypothesis keywords to evidence signals. Facts (evidence) and
interpretations (hypotheses) stay separate; nothing is invented.
"""

from __future__ import annotations

import json
from typing import Any

from src.agent.llm.assist import (
    filter_evidence_ids,
    generate_or_none,
    llm_provider,
)
from src.agent.llm.prompts import evaluation_prompt
from src.agent.llm.schemas import EvaluationResult
from src.agent.state import EvidenceItem, Hypothesis, InvestigationState


def _evidence(state: InvestigationState) -> list[EvidenceItem]:
    return state.get("collected_evidence") or []


def _by_tool(state: InvestigationState, tool: str) -> list[EvidenceItem]:
    return [e for e in _evidence(state) if e.tool == tool]


def _by_source(state: InvestigationState, source: str) -> list[EvidenceItem]:
    return [e for e in _evidence(state) if e.source == source]


def _loki_error_count(state: InvestigationState) -> int:
    n = 0
    for e in _by_source(state, "loki"):
        for en in (e.data.get("entries") or []):
            pf = en.get("parsed_fields") or {}
            if pf.get("level") == "error" or (pf.get("status") or 0) >= 500:
                n += 1
    return n


def _metric_signal(state: InvestigationState, needle: str) -> bool:
    """True if any prometheus evidence query mentions `needle` and has signal."""
    for e in _by_source(state, "prometheus"):
        if needle in e.query:
            if _series_has_signal(e.data):
                return True
    return False


def _series_has_signal(data: dict[str, Any]) -> bool:
    payload = (data.get("data") or {})
    for series in payload.get("result") or []:
        v = series.get("value")
        if v and v[1] not in ("0", "0.0"):
            return True
        for _, val in series.get("values") or []:
            try:
                if float(val) != 0.0:
                    return True
            except (TypeError, ValueError):
                pass
    return False


def _capability_signal(state: InvestigationState, capability: str) -> bool:
    """True if capability-tagged prometheus evidence shows a non-zero value.

    Project-agnostic counterpart to _metric_signal: evidence collected via
    context.metrics.mappings carries `capability`, so evaluation works for
    any project, not just ShopPulse metric names.
    """
    for e in _evidence(state):
        if e.capability == capability and e.source == "prometheus":
            if _series_has_signal(e.data):
                return True
    return False


def _active_fault_names(state: InvestigationState) -> list[str]:
    names = []
    for e in _by_tool(state, "shoppulse_fault_catalog"):
        for f in e.data.get("active_faults") or []:
            names.append(f.get("name", "?"))
    return names


def _commits_count(state: InvestigationState) -> int:
    total = 0
    for e in _by_tool(state, "github_get_commits"):
        total += len(e.data.get("commits") or [])
    return total


def _health_degraded(state: InvestigationState) -> bool:
    for tool in ("shoppulse_health", "app_health_check"):
        for e in _by_tool(state, tool):
            health = e.data.get("health") or e.data
            checks = health.get("checks") or {}
            status = health.get("status")
            if isinstance(status, str) and status.lower() not in ("ok", "healthy", "up", "pass", "passed"):
                return True
            if (checks.get("database") or {}).get("ok") is False:
                return True
    return False


# --- signal evaluators: return (support_count, contradiction_flag) ---
def _signals_fault(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    active = _active_fault_names(state)
    if active:
        support += 2  # direct observation
    if _metric_signal(state, "shoppulse_faults_active"):
        support += 1
    # fault_events logs
    for e in _by_source(state, "loki"):
        for en in (e.data.get("entries") or []):
            line = en.get("line", "")
            if "fault activated" in line or "fault deactivated" in line:
                support += 1
                break
    # explicit contradiction: catalog ran successfully and showed zero active
    # faults AND no fault log lines -> strong refutation
    catalog_ran = bool(_by_tool(state, "shoppulse_fault_catalog"))
    fault_logs = any(
        "fault" in en.get("line", "").lower()
        for e in _by_source(state, "loki")
        for en in (e.data.get("entries") or [])
    )
    contradicted = catalog_ran and not active and not fault_logs
    return support, contradicted


def _signals_deploy(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    commits = _commits_count(state)
    if commits > 0:
        support += 1
    if _by_tool(state, "github_get_commit_details"):
        support += 1
    # build info present means we can compare sha (weak signal)
    if _by_tool(state, "shoppulse_build_info"):
        support += 0  # informational only
    contradicted = commits == 0 and bool(_by_tool(state, "github_get_commits"))
    return support, contradicted


def _signals_db(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    if (_capability_signal(state, "database_connection_pressure")
            or _metric_signal(state, "shoppulse_db_pool_waiting_queries")):
        support += 2
    if (_capability_signal(state, "database_query_duration")
            or _metric_signal(state, "shoppulse_db_query_duration_seconds")):
        support += 1
    if _metric_signal(state, "shoppulse_db_queries_total"):
        support += 1
    for tool in ("shoppulse_health", "app_health_check"):
        for e in _by_tool(state, tool):
            checks = (e.data.get("health") or e.data).get("checks") or {}
            if (checks.get("database") or {}).get("ok") is False:
                support += 2
    contradicted = _health_degraded(state) is False and not support
    return support, contradicted


def _signals_http_error(state: InvestigationState) -> tuple[int, bool]:
    """HTTP 5xx / error-rate spikes - the most common API incident shape.

    Without a dedicated rule these hypotheses fell through to the generic
    catch-all whose threshold (3) is unreachable (max support 2), so every
    api_failure/api_5xx investigation ended 'undetermined' even with clear
    error-rate evidence.
    """
    support = 0
    if (_capability_signal(state, "http_error_rate")
            or _metric_signal(state, "shoppulse_http_errors_total")):
        support += 2
    if _loki_error_count(state) > 0:
        support += 1
    if _health_degraded(state):
        support += 1
    return support, False


def _signals_payment(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    if (_capability_signal(state, "payment_failure_rate")
            or _metric_signal(state, "shoppulse_payment_failures_total")):
        support += 2
    if (_capability_signal(state, "payment_request_rate")
            or _metric_signal(state, "shoppulse_payment_requests_total")):
        support += 1
    for e in _by_source(state, "loki"):
        if 'container="shoppulse-payment"' in e.query:
            if (e.data.get("entries") or []):
                support += 1
    return support, False


def _signals_container(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    if (_capability_signal(state, "cpu_utilization")
            or _metric_signal(state, "container_cpu_usage_seconds_total")):
        support += 1
    if (_capability_signal(state, "memory_utilization")
            or _metric_signal(state, "container_memory_working_set_bytes")):
        support += 1
    # 'up' metric zero for a job would show in prometheus evidence
    for e in _by_source(state, "prometheus"):
        if '"up"' in e.query or e.query.endswith('"up"'):
            data = (e.data.get("data") or {})
            for s in data.get("result") or []:
                v = s.get("value")
                if v and v[1] == "0":
                    support += 2
    if _health_degraded(state):
        support += 1
    return support, False


def _signals_job(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    if (_capability_signal(state, "background_job_failures")
            or _metric_signal(state, "shoppulse_job_failures_total")):
        support += 2
    if (_capability_signal(state, "background_job_duration")
            or _metric_signal(state, "shoppulse_jobs_processed_total")
            or _metric_signal(state, "shoppulse_job_last_success_timestamp_seconds")):
        support += 1
    return support, False


def _signals_latency(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    if (_capability_signal(state, "http_request_latency")
            or _metric_signal(state, "shoppulse_http_request_duration_seconds")):
        support += 1
    if (_capability_signal(state, "database_query_duration")
            or _metric_signal(state, "shoppulse_db_query_duration_seconds")):
        support += 1
    if (_capability_signal(state, "database_connection_pressure")
            or _metric_signal(state, "shoppulse_db_pool_waiting_queries")):
        support += 1
    return support, False


def _signals_generic(state: InvestigationState) -> tuple[int, bool]:
    support = 0
    if _loki_error_count(state) > 0:
        support += 1
    if (_capability_signal(state, "http_error_rate")
            or _metric_signal(state, "shoppulse_http_errors_total")):
        support += 1
    if (_capability_signal(state, "http_request_rate")
            or _metric_signal(state, "shoppulse_http_requests_total")):
        support += 0  # volume alone is not a fault signal
    return support, False


_RULES: list[tuple[tuple[str, ...], Any]] = [
    (("fault", "injection"), _signals_fault),
    (("deploy", "commit", "regression", "build", "release", "configuration"), _signals_deploy),
    (("database", " db", "postgres", "pool", "query", "lock"), _signals_db),
    (("payment", "checkout", "charge", "order payload"), _signals_payment),
    (("container", "cpu", "memory", "resource", "crash", "image", "startup"), _signals_container),
    (("job", "worker", "queue", "background", "retry"), _signals_job),
    (("latency", "slow", "delay", "timeout", "contention"), _signals_latency),
    # after latency: "elevated HTTP request latency" must stay latency-scored
    (("5xx", "http", "endpoint", "error rate"), _signals_http_error),
    (("dependency", "downstream"), _signals_generic),
]


def _score_hypothesis(state: InvestigationState, h: Hypothesis) -> None:
    text = h.description.lower()
    evaluator = _signals_generic
    for keywords, fn in _RULES:
        if any(k in text for k in keywords):
            evaluator = fn
            break
    support, contradicted = evaluator(state)

    # The generic catch-all evaluator produces weak signals; require stronger
    # evidence before declaring "supported" (prevents over-claiming RCA on
    # ambiguous incidents - found by evaluation scenario insufficient_evidence).
    threshold = 3 if evaluator is _signals_generic else 2

    # gather supporting evidence ids for the report
    supporting_ids = [e.id for e in _evidence(state)][:20]

    if contradicted and support == 0:
        h.status = "refuted"
        h.confidence_contribution = 0.0
    elif support >= threshold:
        h.status = "supported"
        h.confidence_contribution = min(0.3, 0.1 * support)
        h.supporting = supporting_ids[:10]
    elif support == 1:
        h.status = "inconclusive"
        h.confidence_contribution = 0.05
    else:
        h.status = "inconclusive"
        h.confidence_contribution = 0.0


async def evaluate(state: InvestigationState) -> dict[str, Any]:
    """Score each hypothesis against collected evidence.

    Deterministic scoring always runs. If an LLM is bound, its assessment
    may PROMOTE an inconclusive hypothesis to supported - but only when it
    cites at least one valid evidence ID. It can never refute a
    deterministic result, invent evidence, or change confidence.
    """
    hypotheses = [Hypothesis(**h) if isinstance(h, dict) else h
                  for h in (state.get("investigation_hypotheses") or [])]
    for h in hypotheses:
        _score_hypothesis(state, h)

    update: dict[str, Any] = {
        "investigation_hypotheses": hypotheses,
        "iteration": (state.get("iteration") or 0) + 1,
    }

    provider = llm_provider()
    if provider is not None:
        system, user = evaluation_prompt(state)
        result = await generate_or_none(
            provider, system=system, user=user,
            schema=EvaluationResult, stage="evaluate",
        )
        if result is not None:
            by_desc = {h.description.strip().lower(): h for h in hypotheses}
            used = False
            for a in result.assessments:
                h = by_desc.get(a.hypothesis.strip().lower())
                if h is None:
                    continue  # model referenced an unknown hypothesis - ignore
                h.llm_reasoning = a.reasoning or None
                valid_sup = filter_evidence_ids(state, a.supporting_evidence_ids)
                valid_con = filter_evidence_ids(state, a.contradicting_evidence_ids)
                h.supporting = list(dict.fromkeys([*h.supporting, *valid_sup]))[:20]
                h.contradicting = list(dict.fromkeys([*h.contradicting, *valid_con]))[:20]
                # conservative promotion only
                if (
                    h.status == "inconclusive"
                    and a.verdict == "supported"
                    and valid_sup
                ):
                    h.status = "supported"
                    h.confidence_contribution = max(h.confidence_contribution, 0.1)
                used = True
            if used:
                update["llm_assisted_stages"] = [
                    *(state.get("llm_assisted_stages") or []), "evaluate"
                ]

    return update
