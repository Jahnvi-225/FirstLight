"""Deterministic hypothesis templates + capability-gated selection.

Each template declares what evidence it needs:
- required_sources: integrations that must be configured
  ("prometheus" | "loki" | "app_health" | "github")
- required_capabilities: metric capabilities that must be mapped
  (see src.agent.tools.queries.CAPABILITIES / resolve_capability_queries)
- requires_shoppulse: ShopPulse-demo-only concepts (fault injection)

Descriptions deliberately reuse the vocabulary the deterministic evaluator
(src.agent.nodes.evaluate) matches on - changing them changes scoring.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.agent.state import InvestigationState
from src.agent.tools.queries import (
    CAPABILITIES,
    resolve_capability_queries,
)


@dataclass(frozen=True)
class HypothesisTemplate:
    id: str
    category: str
    description: str
    keywords: tuple[str, ...] = ()
    required_sources: tuple[str, ...] = ()
    required_capabilities: tuple[str, ...] = ()
    requires_shoppulse: bool = False


TEMPLATES: tuple[HypothesisTemplate, ...] = (
    # -- application failures -------------------------------------------------
    HypothesisTemplate(
        id="app_error_spike", category="application_failures",
        description="unhandled application error or exception spike",
        keywords=("error", "exception", "500", "crash", "bug"),
        required_sources=("loki",),
    ),
    HypothesisTemplate(
        id="app_health_degraded", category="application_failures",
        description="application health endpoint reporting degraded or unhealthy",
        keywords=("health", "unhealthy", "down", "ready", "outage"),
        required_sources=("app_health",),
    ),
    # -- http error spikes ----------------------------------------------------
    HypothesisTemplate(
        id="http_5xx_spike", category="http_error_spikes",
        description="HTTP 5xx error rate spike on application endpoints",
        keywords=("500", "5xx", "error", "api", "endpoint"),
        required_sources=("prometheus",),
        required_capabilities=("http_error_rate",),
    ),
    # -- http latency ---------------------------------------------------------
    HypothesisTemplate(
        id="http_latency_high", category="http_latency",
        description="elevated HTTP request latency",
        keywords=("latency", "slow", "p95", "p99", "timeout", "delay"),
        required_sources=("prometheus",),
        required_capabilities=("http_request_latency",),
    ),
    # -- database failures ----------------------------------------------------
    HypothesisTemplate(
        id="db_unavailable", category="database_failures",
        description="database unavailable or stopped",
        keywords=("database", "db", "postgres", "sql", "down"),
        required_sources=("prometheus", "app_health"),
        required_capabilities=("database_query_duration",),
    ),
    HypothesisTemplate(
        id="db_pool_saturation", category="database_failures",
        description="connection pool saturation",
        keywords=("pool", "connection", "database", "db"),
        required_sources=("prometheus",),
        required_capabilities=("database_connection_pressure",),
    ),
    # -- database performance -------------------------------------------------
    HypothesisTemplate(
        id="db_slow_queries", category="database_performance",
        description="slow queries or lock contention",
        keywords=("slow", "query", "lock", "database", "db"),
        required_sources=("prometheus", "loki"),
        required_capabilities=("database_query_duration",),
    ),
    HypothesisTemplate(
        id="db_query_pool_combo", category="database_performance",
        description="database query slowdown or connection pool saturation",
        keywords=("database", "db", "slow", "pool", "query"),
        required_sources=("prometheus",),
        required_capabilities=("database_query_duration", "database_connection_pressure"),
    ),
    # -- infrastructure pressure ----------------------------------------------
    HypothesisTemplate(
        id="cpu_pressure", category="infrastructure_pressure",
        description="CPU resource saturation on application containers",
        keywords=("cpu", "resource", "contention"),
        required_sources=("prometheus",),
        required_capabilities=("cpu_utilization",),
    ),
    HypothesisTemplate(
        id="memory_pressure", category="infrastructure_pressure",
        description="memory exhaustion or OOM on application containers",
        keywords=("memory", "oom", "resource"),
        required_sources=("prometheus",),
        required_capabilities=("memory_utilization",),
    ),
    HypothesisTemplate(
        id="container_failure", category="infrastructure_pressure",
        description="container stopped, crashed or unhealthy",
        keywords=("container", "crash", "restart", "unhealthy"),
        required_sources=("prometheus", "app_health"),
    ),
    HypothesisTemplate(
        id="resource_contention", category="infrastructure_pressure",
        description="resource contention on api container",
        keywords=("resource", "contention", "slow"),
        required_sources=("prometheus",),
        required_capabilities=("cpu_utilization", "memory_utilization"),
    ),
    HypothesisTemplate(
        id="image_startup_failure", category="infrastructure_pressure",
        description="image or startup failure",
        keywords=("image", "startup", "deploy", "container"),
        required_sources=("prometheus", "app_health"),
    ),
    # -- deployment regressions -----------------------------------------------
    HypothesisTemplate(
        id="deploy_regression", category="deployment_regressions",
        description="recent deployment regression",
        keywords=("deploy", "release", "regression", "recent"),
        required_sources=("github",),
    ),
    HypothesisTemplate(
        id="commit_regression", category="deployment_regressions",
        description="recent commit introduced a regression",
        keywords=("commit", "deploy", "regression", "build"),
        required_sources=("github",),
    ),
    HypothesisTemplate(
        id="build_version_mismatch", category="deployment_regressions",
        description="build/version mismatch between deploy and repo",
        keywords=("build", "version", "sha", "deploy"),
        required_sources=("github", "app_health"),
    ),
    HypothesisTemplate(
        id="config_change_regression", category="deployment_regressions",
        description="configuration change in latest release",
        keywords=("config", "configuration", "release", "deploy"),
        required_sources=("github",),
    ),
    # -- external dependencies -----------------------------------------------
    HypothesisTemplate(
        id="downstream_dependency_failure", category="external_dependencies",
        description="downstream service failure",
        keywords=("dependency", "downstream", "external", "third-party", "service"),
        required_sources=("loki", "prometheus"),
    ),
    HypothesisTemplate(
        id="payment_service_failure", category="external_dependencies",
        description="payment service failure or unavailability",
        keywords=("payment", "checkout", "charge", "card"),
        required_sources=("prometheus", "loki"),
        required_capabilities=("payment_failure_rate",),
    ),
    HypothesisTemplate(
        id="payment_payload_issue", category="external_dependencies",
        description="order payload or amount validation issue",
        keywords=("payment", "order", "payload", "amount", "validation"),
        required_sources=("loki",),
        required_capabilities=("payment_request_rate",),
    ),
    # -- background jobs -------------------------------------------------------
    HypothesisTemplate(
        id="job_failures", category="background_jobs",
        description="background job failures or exhausted retries",
        keywords=("job", "worker", "queue", "background", "retry"),
        required_sources=("prometheus", "loki"),
        required_capabilities=("background_job_failures",),
    ),
    HypothesisTemplate(
        id="job_staleness", category="background_jobs",
        description="background job delay or stale processing",
        keywords=("job", "delay", "stuck", "queue", "worker"),
        required_sources=("prometheus", "loki"),
        required_capabilities=("background_job_duration",),
    ),
    HypothesisTemplate(
        id="job_dependency_failure", category="background_jobs",
        description="downstream dependency failure affecting jobs",
        keywords=("job", "dependency", "worker", "queue"),
        required_sources=("prometheus", "loki"),
    ),
    # -- ShopPulse demo-only: active fault injection --------------------------
    HypothesisTemplate(
        id="fault_injection_api", category="application_failures",
        description="active fault injection on API routes",
        keywords=("fault", "injection", "api"),
        requires_shoppulse=True,
    ),
    HypothesisTemplate(
        id="fault_injection_payment", category="external_dependencies",
        description="active paymentFailure fault injection",
        keywords=("fault", "payment", "injection"),
        requires_shoppulse=True,
    ),
    HypothesisTemplate(
        id="fault_injection_latency", category="http_latency",
        description="active apiLatency fault injection",
        keywords=("fault", "latency", "injection"),
        requires_shoppulse=True,
    ),
    HypothesisTemplate(
        id="fault_injection_job", category="background_jobs",
        description="job delay fault injection active",
        keywords=("fault", "job", "delay", "injection"),
        requires_shoppulse=True,
    ),
)

_BY_ID = {t.id: t for t in TEMPLATES}


def _integrations(state: InvestigationState) -> dict[str, bool]:
    flags = state.get("project_integrations")
    if flags:
        return flags
    return {"prometheus": True, "loki": True, "app_health": True, "github": True}


def available_capabilities(state: InvestigationState) -> set[str]:
    """Metric capabilities this project can actually query."""
    return {
        c for c in CAPABILITIES
        if resolve_capability_queries(state, c)
    }


def template_investigable(t: HypothesisTemplate, state: InvestigationState) -> bool:
    """Deterministic gate: can this project's evidence test the template?"""
    if t.requires_shoppulse and state.get("project_profile") != "shoppulse":
        # Legacy/default target is also the ShopPulse demo.
        if state.get("project_id"):
            return False
    flags = _integrations(state)
    for src in t.required_sources:
        if not flags.get(src, True):
            return False
    if t.required_capabilities:
        caps = available_capabilities(state)
        if not all(c in caps for c in t.required_capabilities):
            return False
    return True


def _keyword_score(t: HypothesisTemplate, text: str) -> int:
    return sum(1 for k in t.keywords if k in text)


def select_templates(
    state: InvestigationState, incident_type: str
) -> list[HypothesisTemplate]:
    """Choose investigable templates relevant to the incident.

    - incident_type == "auto"/"unknown": every investigable template is a
      candidate (evidence decides, nothing is assumed).
    - typed incidents: templates whose keywords match the description,
      falling back to all investigable templates when nothing matches.
    """
    investigable = [t for t in TEMPLATES if template_investigable(t, state)]
    if incident_type in ("auto", "unknown", ""):
        return investigable

    # match keywords against description AND the classified type so e.g.
    # "api_failure" keeps API-scoped templates even with a terse description
    text = f"{state.get('incident_description') or ''} {incident_type}".lower()
    matched = [t for t in investigable if _keyword_score(t, text) > 0]
    return matched or investigable
