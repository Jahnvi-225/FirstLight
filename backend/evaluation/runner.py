"""Evaluation runner for the OpsPilot investigation engine.

Usage:
    # deterministic engine against live ShopPulse stack (no fault injection)
    python -m evaluation.runner --mode deterministic

    # with live fault scenarios (activates + resets ShopPulse faults safely)
    python -m evaluation.runner --mode deterministic --live

    # LLM-assisted (requires LLM_ENABLED=true + GEMINI_API_KEY; skipped otherwise)
    python -m evaluation.runner --mode llm --live

The engine is invoked in-process via src.agent.runner.run_investigation.
An `investigate` callable can be injected for tests.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

EVAL_DIR = Path(__file__).resolve().parent
SCENARIOS_DIR = EVAL_DIR / "scenarios"
REPORTS_DIR = EVAL_DIR / "reports"

sys.path.insert(0, str(EVAL_DIR.parent))

from evaluation.scoring import ScenarioScore, aggregate, score_scenario  # noqa: E402

InvestigateFn = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]


def load_scenarios(only: list[str] | None = None) -> list[dict[str, Any]]:
    scenarios = []
    for f in sorted(SCENARIOS_DIR.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf8"))
        if only and data["id"] not in only:
            continue
        scenarios.append(data)
    return scenarios


# ---------------------------------------------------------------------------
# Optional live ShopPulse scenario setup (outside OpsPilot; manual mechanism)
# ---------------------------------------------------------------------------
class ShopPulseSetup:
    """Activates/resets ShopPulse demo faults for live evaluation runs.

    Uses the documented /__demo/faults API with the demo token from env.
    ALWAYS resets in finally - faults never leak between scenarios.
    """

    def __init__(self) -> None:
        self.base = os.environ.get("SHOPPULSE_API_URL", "http://localhost:3000").rstrip("/")
        self.token = os.environ.get("SHOPPULSE_DEMO_TOKEN", "")
        self.client = httpx.Client(timeout=15.0)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "content-type": "application/json"}

    def activate(self, fault: str, config: dict[str, Any], ttl: int = 600) -> None:
        r = self.client.post(f"{self.base}/__demo/faults",
                             headers=self._headers(),
                             json={"name": fault, "config": config, "ttlSeconds": ttl})
        r.raise_for_status()

    def reset(self) -> None:
        try:
            self.client.post(f"{self.base}/__demo/faults/reset", headers=self._headers())
        except Exception:
            pass

    def traffic(self, calls: list[dict[str, Any]]) -> None:
        for c in calls:
            try:
                self.client.request(c.get("method", "GET"),
                                    f"{self.base}{c['path']}",
                                    json=c.get("body"))
            except Exception:
                pass  # traffic generation is best-effort

    def close(self) -> None:
        self.client.close()


# ---------------------------------------------------------------------------
# Core evaluation
# ---------------------------------------------------------------------------
async def _default_investigate(payload: dict[str, Any], mode: str) -> dict[str, Any] | None:
    from src.agent.llm.provider import DisabledProvider
    from src.agent.llm.factory import get_llm_provider
    from src.agent.runner import run_investigation

    override = DisabledProvider() if mode == "deterministic" else None
    if mode == "llm":
        provider = get_llm_provider()
        if getattr(provider, "name", "") == "disabled":
            return {"_skipped": "LLM credentials not configured"}
        override = provider
    try:
        return await run_investigation(payload, llm_override=override)
    except Exception as exc:
        return {"_error": f"{type(exc).__name__}: {exc}"}


def _payload_for(scenario: dict[str, Any]) -> dict[str, Any]:
    sub = scenario["submit"]
    import time
    end = time.time()
    minutes = sub.get("window_minutes", 60)
    return {
        "incident_type": sub.get("incident_type", "unknown"),
        "incident_description": scenario["description"],
        "severity": sub.get("severity"),
        "detected_at": end,
        "investigation_window": (end - minutes * 60, end),
    }


async def run_evaluation(
    scenarios: list[dict[str, Any]],
    mode: str = "deterministic",
    investigate: InvestigateFn | None = None,
    live: bool = False,
    repeat: int = 1,
) -> dict[str, Any]:
    """Run all scenarios, score results, return a structured report dict."""
    investigate = investigate or (lambda p: _default_investigate(p, mode))
    setup = ShopPulseSetup() if live else None
    scores: list[ScenarioScore] = []
    started = time.time()

    try:
        for scenario in scenarios:
            fault = (scenario.get("setup") or {}).get("fault")
            for rep in range(repeat):
                # live fault setup with guaranteed cleanup
                if setup and fault:
                    cfg = (scenario.get("setup") or {}).get("config") or {}
                    try:
                        setup.activate(fault, cfg)
                        time.sleep(2)  # let fault propagate
                        setup.traffic((scenario.get("setup") or {}).get("traffic") or [])
                    except Exception as exc:
                        scores.append(ScenarioScore(
                            scenario_id=scenario["id"], mode=mode,
                            error=f"setup failed: {exc}"))
                        continue
                try:
                    result = await investigate(_payload_for(scenario))
                except Exception as exc:
                    result = {"_error": f"{type(exc).__name__}: {exc}"}
                finally:
                    if setup:
                        setup.reset()
                        time.sleep(1)

                if result and result.get("_skipped"):
                    scores.append(ScenarioScore(
                        scenario_id=scenario["id"], mode=mode,
                        error=f"skipped: {result['_skipped']}"))
                    continue
                if result and result.get("_error"):
                    scores.append(ScenarioScore(
                        scenario_id=scenario["id"], mode=mode,
                        error=result["_error"]))
                    continue

                sc = score_scenario(scenario, result, mode=mode)
                if repeat > 1:
                    sc.scenario_id = f"{scenario['id']}#run{rep + 1}"
                scores.append(sc)
    finally:
        if setup:
            setup.reset()
            setup.close()

    report = {
        "mode": mode,
        "live": live,
        "repeat": repeat,
        "duration_seconds": round(time.time() - started, 2),
        "aggregate": aggregate(scores),
        "scores": [s.__dict__ for s in scores],
    }
    return report


def write_report(report: dict[str, Any], mode: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    path = REPORTS_DIR / f"eval_{mode}_{ts}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="OpsPilot investigation evaluation")
    parser.add_argument("--mode", choices=["deterministic", "llm"], default="deterministic")
    parser.add_argument("--live", action="store_true",
                        help="activate/reset ShopPulse faults for live scenarios")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scenario", action="append", dest="only",
                        help="run only these scenario ids (repeatable)")
    args = parser.parse_args()

    scenarios = load_scenarios(args.only)
    if not scenarios:
        print("no scenarios matched")
        sys.exit(1)

    report = asyncio.run(run_evaluation(scenarios, mode=args.mode,
                                        live=args.live, repeat=args.repeat))
    out = write_report(report, args.mode)

    agg = report["aggregate"]
    print(f"\n=== Evaluation ({args.mode}{', live' if args.live else ''}) ===")
    print(f"scenarios: {agg['scenarios']}  completed: {agg['completed']}")
    for key in ("classification", "services", "evidence_sources",
                "root_cause_category", "abstention"):
        m = agg[key]
        print(f"  {key}: {m['passed']}/{m['total']} (rate={m['rate']})")
    print(f"  citation_validity_mean: {agg['citation_validity_mean']}")
    print(f"  unsupported_claims_total: {agg['unsupported_claims_total']}")
    print(f"  mean_duration: {agg['mean_duration_seconds']}s  "
          f"mean_tool_calls: {agg['mean_tool_calls']}  mean_iterations: {agg['mean_iterations']}")
    print(f"report: {out}")

    # per-scenario failures
    for s in report["scores"]:
        if s.get("error") or not all(
            v for k, v in s.items()
            if k.endswith("_correct") or k.endswith("_covered") or k == "completed"
        ):
            flags = {k: v for k, v in s.items()
                     if k.endswith("_correct") or k.endswith("_covered")}
            bad = {k: v for k, v in flags.items() if v is False}
            print(f"  [{s['scenario_id']}] error={s.get('error')} failed_checks={bad}")


if __name__ == "__main__":
    main()
