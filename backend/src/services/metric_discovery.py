"""Auto-detect metric capability mappings from a project's Prometheus.

Queries the Prometheus label API for all metric names, classifies them
into standard capabilities by naming convention, and generates the
PromQL each capability needs. The result drops straight into
``project.context.metrics.mappings`` - no hand-written PromQL required.

Heuristics are deliberately conservative: a name maps to at most one
capability, histogram families prefer ``_bucket`` series for
``histogram_quantile``, and counters become ``sum(rate(...[5m]))``.
Unclassifiable metrics are simply ignored - detection never guesses.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from src.connectors.prometheus import PrometheusConnector

logger = logging.getLogger(__name__)

# Monitoring-infra metric prefixes - excluded from application capabilities
# (they describe Prometheus/Grafana/Loki itself, not the monitored app).
# Infra capabilities (cpu/memory/network) may still use container_/node_.
_APP_EXCLUDE = re.compile(
    r"^(prometheus|grafana|loki|alloy|alertmanager|node_exporter|node|process|go|promhttp|container)_",
    re.I,
)

# (capability, name-regex, query-kind)
# Ordered most-specific first; a metric name is claimed by the first match.
# db/sql tokens use boundaries so "tsdb"/"gdb" don't false-positive.
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("payment_failure_rate", re.compile(r"payment.*(fail|error|declin)", re.I), "counter"),
    ("payment_request_rate", re.compile(r"payment.*(request|total|count|transaction)", re.I), "counter"),
    ("payment_latency", re.compile(r"payment.*(duration|latency|elapsed).*(bucket|seconds)", re.I), "histogram"),
    ("http_error_rate", re.compile(
        r"(http|api).*(error|errors|5xx|failure|failures)"
        r"|(^|_)errors(_total|_count|_sum)?$|error_rate|http_5", re.I), "counter"),
    ("http_request_latency", re.compile(
        r"(http|api|request|endpoint|response).*(duration|latency|elapsed|response_time)"
        r"|http.*_bucket", re.I), "histogram"),
    ("http_request_rate", re.compile(
        r"(http|api|request).*(requests|http|hits|calls).*(_total|_count|_sum)?$"
        r"|http_requests|requests_total", re.I), "counter"),
    ("database_query_duration", re.compile(
        r"(^|_)(db|database|sql|postgres|pg)(_|$).*(duration|latency|query_time|elapsed)"
        r"|pg_stat_statements.*(mean|total)_time", re.I), "histogram"),
    ("database_connection_pressure", re.compile(
        r"(pool|pg_stat_activity|connection).*(waiting|active|idle|size|max|saturat"
        r"|queued|in_use|exhausted)"
        r"|(^|_)(db|database)(_|$).*(pool|connection)", re.I), "gauge"),
    ("background_job_failures", re.compile(
        r"(job|worker|background|queue|task).*(fail|error|dead).*(total|count|rate)?", re.I), "counter"),
    ("background_job_duration", re.compile(
        r"(job|worker|background|queue|task).*(duration|elapsed|processing|runtime)"
        r"|job.*_bucket", re.I), "histogram"),
    ("cpu_utilization", re.compile(
        r"(container|node|process|pod).*cpu.*(usage|util|seconds|load)", re.I), "cpu"),
    ("memory_utilization", re.compile(
        r"(container|node|process|pod).*memory.*(working_set|usage|rss|bytes)"
        r"|memusage", re.I), "gauge"),
    ("network_activity", re.compile(
        r"(container|node|pod).*(network|net).*(receive|transmit|bytes|packets)", re.I), "rate"),
]

_SUFFIXES = ("_bucket", "_sum", "_count", "_total", "_created", "_gsum", "_gcount")
_MAX_QUERIES_PER_CAPABILITY = 2


def _base(name: str) -> str:
    for suf in _SUFFIXES:
        if name.endswith(suf):
            return name[: -len(suf)]
    return name


def _counter_query(name: str) -> str:
    return f"sum(rate({name}[5m]))"


def _rate_query(name: str) -> str:
    return f"sum(rate({name}[5m]))"


def _histogram_query(bucket_name: str) -> str:
    return f"histogram_quantile(0.95, sum by (le) (rate({bucket_name}[5m])))"


def _gauge_query(name: str) -> str:
    return f"sum({name})"


def _build_query(kind: str, name: str, names: set[str]) -> str | None:
    """PromQL for one metric name; histogram kinds prefer the _bucket series."""
    if kind == "counter":
        return _counter_query(name) if name.endswith(("_total", "_count", "_sum")) else _gauge_query(name)
    if kind == "rate":
        return _rate_query(name)
    if kind == "gauge":
        return _gauge_query(name)
    if kind == "cpu":
        # cpu seconds counters -> rate; plain gauges -> instant
        return _rate_query(name) if name.endswith(("_total", "_seconds_total")) else _gauge_query(name)
    if kind == "histogram":
        if name.endswith("_bucket"):
            return _histogram_query(name)
        bucket = f"{_base(name)}_bucket"
        if bucket in names:
            return _histogram_query(bucket)
        if name.endswith(("_sum", "_count")):
            return None  # histogram family without usable bucket series
        # plain gauge-style latency metric -> report latest value
        return f"max({name})"
    return None


_INFRA_CAPABILITIES = {"cpu_utilization", "memory_utilization", "network_activity"}

# Exporter/infra prefixes - still eligible (a Postgres-only project legitimately
# maps pg_stat_*), but ranked below app-prefixed metrics within a capability.
_EXPORTER_PREFIX = re.compile(
    r"^(prometheus|grafana|loki|alloy|alertmanager|container|node|process|go|"
    r"promhttp|pg|postgres|mysql|mongo|redis)_", re.I,
)


def classify_metrics(names: list[str]) -> dict[str, dict[str, Any]]:
    """Map raw Prometheus metric names to capability query mappings.

    Returns ``{capability: {"queries": [{"name", "instant"}, ...]}}`` —
    the exact shape ``context.metrics.mappings`` expects.
    """
    name_set = set(names)
    claimed: set[str] = set()
    found: dict[str, list[tuple[str, str]]] = {}  # capability -> [(query_name, promql)]

    for capability, pattern, kind in _RULES:
        matches = sorted(
            n for n in names
            if n not in claimed
            and (_APP_EXCLUDE.match(n) is None or capability in _INFRA_CAPABILITIES)
            and pattern.search(_base(n))
        )
        # prefer richer/canonical series names per kind; app-prefixed metrics
        # outrank exporter/infra prefixes within the same capability
        def _rank(n: str) -> tuple[int, int, int, str]:
            pri = 0 if n.endswith("_bucket") else 1 if n.endswith(("_total", "_count")) else 2
            canon = 0
            if kind == "cpu" and "usage_seconds" in n:
                canon = -1
            if kind == "gauge" and "working_set" in n:
                canon = -1
            if kind == "histogram" and n.endswith("_bucket"):
                canon = -1
            exporter = 1 if _EXPORTER_PREFIX.match(n) else 0
            return (pri, canon, exporter, n)
        matches.sort(key=_rank)
        seen_promql: set[str] = set()
        for name in matches[:_MAX_QUERIES_PER_CAPABILITY]:
            promql = _build_query(kind, name, name_set)
            if promql is None or promql in seen_promql:
                continue
            seen_promql.add(promql)
            claimed.add(name)
            found.setdefault(capability, []).append((name, promql))

    mappings: dict[str, dict[str, Any]] = {}
    for capability, queries in found.items():
        mappings[capability] = {
            "queries": [
                {"name": f"auto_{name}"[:80], "instant": promql}
                for name, promql in queries
            ]
        }
    return mappings


async def discover_metric_mappings(
    prometheus_url: str, token: str = "", timeout: float = 10.0
) -> dict[str, Any]:
    """Fetch metric names from a Prometheus and classify them.

    Returns ``{"mappings": {...}, "metric_count": int,
    "capabilities": [capability names detected]}``.
    Raises connector errors on unreachable/invalid endpoints.
    """
    connector = PrometheusConnector(
        base_url=prometheus_url, token=token, timeout_seconds=timeout
    )
    try:
        names = await connector.metric_names()
    finally:
        await connector.aclose()

    # drop internal/auxiliary series that carry no signal
    names = [n for n in names if not n.startswith(("scrape_", "promhttp_", "up", "ALERTS"))]
    mappings = classify_metrics(names)
    logger.info(
        "metric discovery: %d series -> %d capabilities",
        len(names), len(mappings),
    )
    return {
        "mappings": mappings,
        "metric_count": len(names),
        "capabilities": sorted(mappings.keys()),
    }
