# Turn 06 — Gate B Auditor, `diverse_panel`, and Benchmark Harness

- **Timestamp:** 2026-12-22 16:14 IST
- **Branch:** `turn-6-gate-b-benchmarks` (from `main` at `43c0126`)
- **Decay Audit:** 2026-12-22 20:41 IST, `FIX_FIRST`, all approved fixes applied (section 6)
- **Commit SHA:** `PENDING` *(backfilled in Turn 7)*

## 1. Functional completeness
- **Gate B:** one isolated call per output that passed Gate A, after the judges finish. Six checks: cited facts, required concessions, role limits, fair opposition, hindsight, and labelled guesses.
- **Never blocking:** a flag, timeout, HTTP error, unusable reply, or budget stop is stored on that output. The brief, ruling, and run status stay as they were.
- **UI:** each card names its audit state, with the six checks in an expandable section. The checkbox explains the extra calls.
- **429 jitter:** `Retry-After` waits get up to 0.75s of random jitter after the clamp.
- **`diverse_panel`:** seven models from seven vendors, plus a separate auditor.
- **Benchmarks:** `run_benchmarks.py` with `order-bias` and `presets`, `--dry-run`, and a hard `--max-calls` limit.
- **Not complete:** order bias and every paid preset are unmeasured. See `docs/BENCHMARK.md`.

## 2. Sound verification
- `ruff`, `mypy --strict src`, `validate_assets` (4 presets), and `node --check src/static/app.js`: passed.
- `pytest -v`: 218 passed, 0 warnings (169 existing, 49 new; 4 of them from the Decay Audit).
- 29 deliberate breakages in a scratch copy were each caught. One was missed at first (audit errors saved without redaction) and led to a new test.
- Both experiments passed with `--dry-run`.
- Browser pass against the real app with mocked replies, a throwaway database, and `default-src 'self'`:

| Area | Checked |
| --- | --- |
| Audit states | Waiting, running, passed, flagged, failed (HTTP 500 and unusable reply), off, skipped |
| Flow | Audits start only after the judges; judgment panel stays locked until they finish |
| Recovery | Advocate failure, retry, then all 7 audits; reload of a finished run |
| Security | Script and image payloads in audit text and error messages stayed plain text; 0 CSP violations |
| Layout | 375px with no page overflow |

- **Live run (once, `free`):** partial. 12 of 12 calls used, 9 x HTTP 429, 2 timeouts, 1 verdict, $0, 12 ledger rows. No judge has a verdict in both orders.

## 3. Engineering hygiene
- No schema migration and no new table. Audits use the existing `gate_b_result_json` column and the append-only ledger.
- `set_gate_b_result` writes only that column, and only on a `PASSED` row.
- Existing tests about the 7-agent core now set `gate_b_enabled: false`, and exact 429 waits became ranges. No assertion was removed.
- No model slug appears in Python code.

## 4. Rationale & communication
- `ADR-008` records why audits run last, reserve $0.005, and use a suffixed ledger role.
- **Change from the approved plan:** Jon Snow's `diverse_panel` fallback is `mistralai/mistral-5-nano`, not `mistralai/mistral-large-4-0`. The catalog says the latter accepts only `high` or `none` effort, so `low` risked HTTP 400.
- All 16 `diverse_panel` models declare `reasoning` in the OpenRouter catalog, checked before `reasoning_effort` was set.

## 5. Full auditability
- **Updated:** `SPEC.md`, `DESIGN_SPEC.md`, `docs/COORDINATION_DESIGN.md`, `docs/DECISIONS.md`, `docs/LESSONS_LEARNED.md`, `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`, `CHANGELOG.md`, `README.md`.
- **Added:** `docs/BENCHMARK.md` and the raw live report in `docs/benchmarks/`.
- **Backfilled:** Turn 5 as `b58e19d` (merge `43c0126`).
- **Closed from Turn 5:** a missing API key now shows its own error code, and `DESIGN_SPEC.md` says a reached cap pauses every preset.
- **Open risks:**
  - Gate B has never run against a live model, so its accuracy is unknown.
  - Seven parallel free-tier agents remain untested, and `z-ai/glm-5.3:free` refused all 9 benchmark requests.
  - With Gate B on, a run needs at least 14 calls. At 50 free requests a day that is about 3 runs, so Turn 7 should decide the default for the public deployment.
  - Judge audits cannot detect a misquoted advocate, because the briefs are withheld.
  - The browser checks were run by hand and are not part of the automated suite.
  - Audit spend can still cause a later judge retry, or a concurrent run, to be refused by a budget cap (`ADR-008`).

## 6. Module 16 Decay Audit
- **Method:** a read-only Critic pass over Turns 1–6, with suspected defects reproduced in a scratch copy using mocked calls. Not covered: live PostgreSQL, Render, and a browser.
- **Verdict:** `FIX_FIRST`. No path was found where Gate B overwrites a `PASSED` output.

| Finding | Fix |
| --- | --- |
| The docs said audits can never take a judge's budget. A judge retry and a concurrent run were both refused because of audit spend. | Claim limited to one Stage 2 pass; both limits documented |
| The UI said "a separate model" audits each output. It is the agents' own model on three of four presets, fully or in part. | UI and docs corrected |
| `run_benchmarks presets` stopped by a budget cap exited 0 and counted agents that were never called. | Reports the stop, exits 1, counts sent calls only |
| Cost caps, reservations, and fallback prices were described as firmer than they are. | Wording corrected |
| A crash between a judge failure and the audits left the audits blank. | Recorded as `INTERRUPTED` |
| Failed audits cannot be re-run, and no document said so. | Stated in `SPEC.md` §5 |
| Deployment and PostgreSQL risks. | Ten items under Turn 7 in `docs/ROADMAP.md` |

- **Cleanups:** Stage 1 crash recovery keeps `BUDGET_EXCEEDED`; blocked audits show 0 attempts; the auditor prompt example is balanced; wording drift is synced.
- **Tests:** 4 added and 2 extended. All 6 fail on the pre-audit source.
- **Final gates:** `ruff`, `mypy --strict src` (27 files), `validate_assets` (9/9), and `node --check`: passed. `pytest -v`: 218 passed, 0 warnings.
- **Left for later:** unused code and the near-duplicate `_execute_advocate` / `_execute_judge`.
