# Turn 04.1 — Free Preset on GLM & HTTP 429 Backoff

- **Timestamp:** 2026-12-22 15:10 IST
- **Branch:** `fix/free-preset-glm` (from `main` at `55fbda7`)
- **Commit SHA:** `PENDING` *(backfilled next turn)*

## 1. Functional completeness
- All `"free"` roles use `z-ai/glm-5.3:free` with `reasoning_effort: "low"` and the `openrouter/free` fallback.
- HTTP 429 on the primary model is retried on the primary up to 2 times before the fallback. Waits use a positive numeric `Retry-After` clamped to 0.5–8s, otherwise 2s then 4s plus up to 0.75s of jitter.
- HTTP 502/503/504, timeouts, and transport errors still fall back immediately. The fallback gets one attempt.
- OpenRouter's reason for a 429 is redacted, truncated, and logged at `WARNING`.

## 2. Sound verification
- `ruff check src tests`: All checks passed! `mypy --strict src`: no issues in 25 source files. `validate_assets`: 9/9.
- `pytest -v`: 136 passed, 0 warnings. Sleeps are injected, so no test waits.
- 12 deliberate breakages of the new behaviour were each caught by a test. One new redaction test was too weak at first and was corrected.
- Live smoke (`--preset free`, 15:09 IST):

```text
run_id=7504eae5-03ee-4b1e-862d-291ca172e509 preset=free
role_id=jon_snow role_version=v1.0 model_id=z-ai/glm-5.3:free
status=PASSED attempt_count=1
tokens_in=2107
tokens_out=721
usage.cost=0.000000
run.total_cost_usd=0.000000
ledger_entries (3):
  id=5 status=RETRIED model_id=z-ai/glm-5.3:free tokens_in=0 tokens_out=0 cost_usd=0.000000 latency_ms=1963 error_code=HTTP_429
  id=6 status=RETRIED model_id=z-ai/glm-5.3:free tokens_in=0 tokens_out=0 cost_usd=0.000000 latency_ms=1742 error_code=HTTP_429
  id=7 status=SUCCEEDED model_id=z-ai/glm-5.3:free tokens_in=2107 tokens_out=721 cost_usd=0.000000 latency_ms=11784 error_code=None
```

## 3. Engineering hygiene
- `SPEC.md`, `DESIGN_SPEC.md`, `AGENTS.md`, and `assets/` are unchanged.
- The old "one 429 goes straight to the fallback" test case contradicted the approved policy. It was replaced by tests for recovery, exhaustion, a 503 after a 429, and cancellation while waiting.

## 4. Rationale & communication
- Each failed call writes its ledger row and releases its reservation before any wait, so nothing is held while sleeping.
- Reported agent latency sums HTTP time only. Backoff waits are not included.

## 5. Full auditability
- **Decision record:** `ADR-006` amendments in `docs/DECISIONS.md`; policy in `docs/COORDINATION_DESIGN.md` Section 4.
- **Open risks:**
  - Four parallel free-tier advocates have not been tested live.
  - Retries add requests, which may count against the 50/day free quota.
  - `openrouter/free` timed out in both live attempts, so it is a weak fallback.
