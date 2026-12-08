"""Markdown report generation for evaluation results."""

from __future__ import annotations

from typing import Any


def to_markdown(report: dict[str, Any]) -> str:
    agg = report.get("aggregate", {})
    lines = [
        f"# Investigation Evaluation Report - {report.get('mode', '?')}",
        "",
        f"- Live scenarios: {report.get('live')}",
        f"- Repeat: {report.get('repeat')}",
        f"- Duration: {report.get('duration_seconds')}s",
        "",
        "## Aggregate metrics (per-category, no hiding aggregate)",
        "",
        "| Metric | Passed | Total | Rate |",
        "|---|---|---|---|",
    ]
    for key in ("classification", "services", "evidence_sources",
                "root_cause_category", "abstention"):
        m = agg.get(key, {})
        lines.append(f"| {key} | {m.get('passed')} | {m.get('total')} | {m.get('rate')} |")
    lines += [
        "",
        f"- citation_validity_mean: {agg.get('citation_validity_mean')}",
        f"- unsupported_claims_total: {agg.get('unsupported_claims_total')}",
        f"- mean_duration_seconds: {agg.get('mean_duration_seconds')}",
        f"- mean_tool_calls: {agg.get('mean_tool_calls')}",
        f"- mean_iterations: {agg.get('mean_iterations')}",
        f"- total_evidence: {agg.get('total_evidence')}",
        "",
        "## Per-scenario results",
        "",
        "| Scenario | Completed | Type | RC category | Conf | Evidence | Tools | Iters | Errors |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for s in report.get("scores", []):
        conf = ""
        # confidence isn't in ScenarioScore dict; pull from missing? keep blank
        lines.append(
            f"| {s.get('scenario_id')} | {s.get('completed')} | "
            f"{s.get('actual_incident_type')} | {s.get('actual_root_cause_category')} | "
            f"{conf} | {s.get('evidence_count')} | {s.get('tool_calls')} | "
            f"{s.get('iterations')} | {s.get('error') or ''} |"
        )
    lines.append("")
    return "\n".join(lines)
