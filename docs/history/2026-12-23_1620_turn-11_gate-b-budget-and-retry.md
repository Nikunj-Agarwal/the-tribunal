# Turn 11 — Gate B Token Budget, Status Pill, and Restricted Audit Retry

- **Timestamp:** 2026-12-23 16:20 IST
- **Branch:** `turn-11-gate-b-budget-and-retry` (from `main` at `e448992`)
- **Commit SHA:** `1329a21` (merge `035bccb`)

## 1. Functional completeness
- **Budget:** `gate_b_auditor` has `max_tokens: 6144`, `timeout_s: 60`, and `reasoning_effort: "low"` in all four presets. Before, the limit was 4096 in code, and the timeout was 30s on paid presets.
- **Reasoning settings:** a role can set `reasoning_effort` or `reasoning_max_tokens`, never both. Config loading rejects the pair, and each request carries at most one.
- **Diagnosis:** an empty reply or unusable audit JSON names `finish_reason` on the card and in the log.
- **Retry Audit:** `POST /api/runs/{run_id}/retry-audit/{role_id}` and a button on the card, only for an audit that failed to execute. Passed and flagged audits return `400`.
- **Status:** the run header shows the Gate B state, and Past Runs shows a `Gate B` badge. `GET /api/runs` already returned `gate_b_enabled`.
- **Not complete:** the fix has not been confirmed with a live run.

## 2. Sound verification
- `ruff check src tests`, `mypy --strict src` (27 files), `validate_assets` (9 of 9), `node --check`, and `pre_commit_check`: passed. `pytest -v`: 294 passed, 0 warnings (261 before, 33 new).
- **Mutations:** 17 deliberate defects in scratch copies, 16 caught. The other removed the active-task check from `retry_audit`. It changes no behaviour, because the run-status check beside it refuses the same requests. The check stays as a second guard.
- **Browser, against an offline stub:** the pill went from `5/7 clean · 1 flagged · 1 unaudited` to `auditing 6/7` to `6/7 clean · 1 flagged`. The button disappeared after success, direct requests on the flagged and passed cards returned `400`, and there were 0 CSP violations.
- **Existing tests:** two assertions that pinned the old limits (4096 tokens, 30s) now expect 6144 and 60s. None was removed or weakened.
- **Not tested:** any live model call.

## 3. Engineering hygiene
- The six core invariants are unchanged. An audit retry sends one output to the auditor, never changes a verdict or the run's earned status, and only appends to the ledger.
- The retry reuses the existing Gate B pass, task guard, crash recovery, and retry rate limit. There is no new table or run status.
- The run cap is checked before a retry starts. If the cap has less room than one reservation, the attempt is recorded as `BUDGET_EXCEEDED` and no request is sent.

## 4. Rationale & communication
- `ADR-010` explains the token starvation and why only execution errors can be retried.
- **Evidence for the bug:** the project owner's report. No run ID or ledger row from that session is in the repository.
- **Checked on 23 December in OpenRouter's public docs and catalog:** reasoning and reply share `max_tokens`; effort and token budget are alternatives; this model offers `low` but not `minimal`; one provider of it caps output at 4096, and a request for 6144 is not routed there.
- **Same risk elsewhere:** on `economy` and `frontier_judges`, advocates use the same model with 4096 tokens and no effort setting, and the catalog gives `high` as its default. This turn did not change them.

## 5. Full auditability
- **Updated:** `SPEC.md` (Sections 3, 5, 6, and 7, limited to the three approved additions), `README.md`, `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, `docs/COORDINATION_DESIGN.md`, `docs/DECISIONS.md` (`ADR-010`), `docs/LESSONS_LEARNED.md` (27 and 28), `docs/ROADMAP.md`. Backfilled the Turn 10 SHAs (`7cb618d`, merge `e448992`).
- **Checked, no change needed:** `AGENTS.md`, `docs/BENCHMARK.md`, and `.env.example`.
- **Left unchanged on purpose:** `DESIGN_SPEC.md` does not list the Retry Audit control or the header status. It needs explicit approval, which covered only `SPEC.md`.
- **Follow-up:** the owner approved the `DESIGN_SPEC.md` change after the merge, and it now describes both. No code changed.
