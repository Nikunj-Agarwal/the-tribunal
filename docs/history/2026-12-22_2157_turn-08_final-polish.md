# Turn 08 — Live Free-Preset Fix and Submission Close-Out

- **Timestamp:** 2026-12-22 21:57 IST
- **Branch:** `turn-8-final-polish` (from `main` at `f2a6485`)
- **Commit SHA:** `0008f9e` (merge `96d7e5a`)

## 1. Functional completeness
- The `free` preset calls `openrouter/free` first and falls back to `z-ai/glm-5.3:free`. Timeouts are 75s for Advocates and Judges and 60s for Gate B.
- `README.md` gives reviewers the live URL, the live stack, and a four-step verification guide.
- **Not complete:** no live run has used the new settings, and no live run has reached the judges yet.

## 2. Sound verification
- `ruff`, `mypy --strict src`, `validate_assets`, `node --check`, and `pre_commit_check`: passed. `pytest -v`: 257 passed, 0 warnings (4 new).
- With the old client restored in a scratch copy, 2 tests fail, so the timeout change is covered.
- The live evidence was read from the public API of the deployed app, run `071ca803-6e8f-413d-8182-1203b147c360`: 36 ledger rows, 27 of them GLM HTTP 429s.
- **Not tested:** a live model call, and saving a Human Judgment to Neon.

## 3. Engineering hygiene
- `timeout_s` was not a config field before this turn, and unknown fields are rejected. It is now optional on `ModelSelection`, and the client uses it on all three call paths. An explicit argument still wins.
- It is capped at 120s, below the 180s after which startup recovery treats a silent run as interrupted.
- Existing assertions were updated to the new models. None was removed.

## 4. Rationale & communication
- GLM refused every live call and cost each attempt 3 calls and about 15 seconds. Starting with `openrouter/free` saves both.
- `openrouter/free` is not reliable either. It passed 3 of 9 requests: 3 replies were empty, 2 timed out at 45s, and 1 failed Gate A. All 6 failures were for Daenerys, and the run ended `FAILED_STAGE_1`.
- The longer timeout can help only with the timeouts. Empty replies still need **Retry Agent**.
- `free` is no longer a single-model baseline, because the router picks a model per call.

## 5. Full auditability
- **Updated:** `CHANGELOG.md`, `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`, `docs/DECISIONS.md` (`ADR-002`, `ADR-006`), `docs/BENCHMARK.md`, `docs/COORDINATION_DESIGN.md`, `docs/LESSONS_LEARNED.md`. Turn 7b backfilled as `affbf67` (merge `f2a6485`).
- **Left as is:** `SPEC.md` still stated 45/60/30s for every preset, because changing it needs explicit approval. Approved and synced in the addendum below.
- **Open risks:** the free tier's daily quota is shared by all visitors, and the real proxy hop count on Railway has not been measured.

## Addendum — Empty-reply retry (2026-12-22 22:03 IST, branch `fix/empty-reply-retry`)
- **Change:** when the primary model returns HTTP 200 with no content, the client writes a `RETRIED` row with `EMPTY_RESPONSE_CONTENT` and asks the primary once more. A second empty reply fails loudly. The fallback is not used.
- **Bug found by the new test:** an agent's totals counted only the call that succeeded, so a billed empty reply would have been missing from its card. Totals now cover every call.
- **Verification:** `pytest -v`: 261 passed, 0 warnings. The 4 new tests cover recovery, two empty replies, the call limit, and the budget cap, and all 4 fail on the old client.
- **Docs:** `SPEC.md` timeouts and the `AGENTS.md` hosting line synced with approval.
- **Not tested:** a live run.
