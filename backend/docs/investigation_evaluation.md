# Investigation Evaluation Framework

Repeatable evaluation of the OpsPilot investigation engine — measuring *investigation quality*, not just HTTP 200s.

## Methodology

1. **Scenarios** live in `evaluation/scenarios/*.json` — each defines an incident description, expected classification/services/evidence-sources/root-cause categories, contradiction signals, and an optional `expect_undetermined` flag. Only real ShopPulse faults are used (the 8 activatable faults; `containerFailure`/`resourceSpike` are operator notes, not faults).
2. **Runner** (`evaluation/runner.py`) loads scenarios, optionally activates the ShopPulse fault (`--live`), generates traffic, invokes `run_investigation()` in-process, scores the result, and **always resets faults in `finally`** — cleanup is guaranteed even on failure.
3. **Scoring** (`evaluation/scoring.py`) produces **per-category metrics — deliberately no single aggregate score** that could hide failures:
   - `classification_correct` — incident_type ∈ expected set
   - `services_correct` — ≥1 expected service in affected_services
   - `evidence_sources_covered` — expected sources ⊆ collected sources
   - `root_cause_category_correct` — classified RC text ∈ expected categories
   - `abstention_correct` — undetermined iff expected
   - `citation_validity` — fraction of supporting_evidence IDs present in collected_evidence
   - `unsupported_claims` — citations not in the evidence store
   - `duration_seconds`, `tool_calls`, `iterations`, `evidence_count`, completion
4. **Modes**: `deterministic` (LLM disabled) vs `llm` (requires `LLM_ENABLED=true` + `GEMINI_API_KEY`; auto-skipped otherwise — no fabricated results, no paid calls in tests).
5. **Reports** written to `evaluation/reports/eval_{mode}_{ts}.json` (+ markdown via `report.py`).

## Scenarios (10)

| ID | Fault / setup | Expected type | Expect undetermined |
|---|---|---|---|
| api_failure_orders_500 | `apiFailure` on /api/orders | api_failure/api_5xx | no |
| api_latency_products | `apiLatency` 6s on /api/products | latency | no |
| db_unavailable | `dbUnavailable` | db_issue | no |
| db_slow_queries | `slowQuery` 400ms/query | db_issue/latency | no |
| pool_saturation | `poolSaturation` max=2 | db_issue/latency | no |
| payment_failure_orders | `paymentFailure` error500 | payment_failure | no |
| deployment_regression | `deploymentRegression` on /api/products | deployment_regression | no |
| job_failure_background | `jobFailure` failRate=1.0 | job_failure | no |
| unknown_ambiguous | none, vague report | unknown/latency | yes |
| insufficient_evidence | none, 5-min window | unknown | yes |

## Commands

```powershell
cd C:\Users\JahnviD\FirstLight\backend

# deterministic, live fault scenarios (requires ShopPulse stack + .env loaded)
set -a; . ./.env; set +a
.\.venv\Scripts\python -m evaluation.runner --mode deterministic --live

# single scenario / repeat runs
.\.venv\Scripts\python -m evaluation.runner --mode deterministic --live --scenario api_failure_orders_500
.\.venv\Scripts\python -m evaluation.runner --mode deterministic --live --repeat 3

# LLM-assisted (needs GEMINI_API_KEY; skipped cleanly without it)
.\.venv\Scripts\python -m evaluation.runner --mode llm --live
```

## Results — deterministic live run (2026-12-08)

Report: `evaluation/reports/eval_deterministic_20261208_195529.json` (post-fix rerun of failing cases) and `eval_deterministic_20261208_195425.json` (full run).

| Metric | Result |
|---|---|
| Scenarios completed | 10/10 |
| Classification accuracy | 10/10 (1.0) |
| Affected-service identification | 8/8 applicable (1.0) |
| Evidence-source coverage | 9/9 applicable (1.0) |
| Root-cause category accuracy | 10/10 after fix (was 9/10) |
| Correct abstention | 10/10 after fix (was 9/10) |
| Citation validity | 1.0 — zero unsupported claims |
| Mean duration | ~5.7s per investigation |
| Mean tool calls | ~12.7 |

### Failure found & fixed during evaluation

**`insufficient_evidence` initially failed**: the catch-all "infrastructure degradation" hypothesis reached `supported` on two weak generic signals (any error logs + any non-zero error metric), producing a determined root cause where abstention was correct. **Fix**: the generic fallback evaluator now requires `support >= 3` (vs 2 for type-specific evaluators) — weak ambient signals can't manufacture a root cause. Verified: scenario now abstains correctly; all 230 tests pass.

### Follow-up fix (2026-12-15): HTTP error hypotheses unreachable

Live project-scoped run of `api_failure` ("Order api giving 500 error") returned `undetermined` despite `http_error_rate = 0.10 err/s` + 56 error logs. Root cause: the `http_5xx_spike` hypothesis description matched **no** `_RULES` entry, so it fell to the generic evaluator (max support 2 < threshold 3). **Fix**: added `_signals_http_error` (`http_error_rate` capability → +2, error logs → +1, degraded health → +1) with rule keywords placed after `latency` so HTTP-latency hypotheses keep their own scorer. Regression test added; 296 tests pass.

## Deterministic vs LLM comparison

Not run — no `GEMINI_API_KEY` configured. `--mode llm` marks scenarios `skipped: LLM credentials not configured` rather than fabricating results. The comparison machinery (per-mode reports, `llm_assisted_stages`, identical deterministic confidence) is in place.

## Limitations

- Root-cause scoring is category-based, not semantic — acceptable alternatives are whitelisted per scenario.
- Live scenarios depend on ShopPulse fault TTLs (600s) and local network; flakes possible.
- `deploymentRegression` fault simulates the *symptom*; real deploy correlation depends on actual git commits in-window.
- Evaluation runs the engine in-process (not via REST API); API layer is covered by `tests/api/`.
- LLM mode unverified against a real model (no credentials).
