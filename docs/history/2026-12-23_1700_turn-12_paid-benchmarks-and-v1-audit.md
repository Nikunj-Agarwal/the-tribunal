# Turn 12 — Paid Benchmarks and v1.0.0 Audit

- **Timestamp:** 2026-12-23 17:00 IST
- **Branch:** `turn-12-paid-benchmarks-and-v1-audit` (from `main` at `7070a13`)
- **Commit SHA:** `833ccef` (merge `f59f72b`), tag `v1.0.0`

## 1. Functional completeness
- **Preset comparison, Gate B on:** `economy` completed for $0.0140. `frontier_judges` ended `PARTIAL_FAILURE` at $0.0760, because Judge A timed out on both of its models. `diverse_panel` ended `FAILED_STAGE_1` in both of its runs, on a different advocate each time.
- **Budget cap:** no run reached $0.15, so there is no cap finding to record. The cap was not changed.
- **Order bias:** no verdict changed in 9 `economy` pairs or 3 `frontier_judges` pairs. The sample is small, and it covers one case.
- **Version:** `pyproject.toml` and the API now say `1.0.0`. No other code changed.
- **Not complete:** `diverse_panel` judges and audits are not measured. The live app has no paid run, custom charge sheet, or simulated failure.

## 2. Sound verification
- `ruff check src tests`, `mypy --strict src` (27 files), `validate_assets` (9 of 9), and `node --check`: passed. `pytest -v`: 294 passed, 0 warnings.
- **Links:** every internal Markdown link resolves, and every commit SHA named in the docs exists.
- **Live app, read on 23 December at 16:58 IST:** `/health` returns `ok`, and the served `app.js` and `styles.css` match `main`. `/api/runs` lists one run, `071ca803-6e8f-413d-8182-1203b147c360` (`free`, `COMPLETED`, 7 of 7 passed, 48 ledger rows, Human Judgment stored). Its `case_sha256` is `f21e2511415cb6e64b4845aaec30e25048d97d444f7f71ccfb3b66863bf56c96`.

### Saved exports are not live-site evidence
The owner's folder outside the repository holds a Protocol and a Budget JSON for each of four `economy` runs. The live API returns 404 for all four. The first one starts at ledger row 1, while the live database already had 48 rows, so they came from a different database. Which instance produced them is unknown.

| Run ID | What it shows | Ledger rows | Cost | Human Judgment |
| --- | --- | --- | --- | --- |
| `6db43b9f-ce1b-4ae0-b274-0f7871d7300c` | `TRB-JS-001`, Gate B on: 1 of 7 clean, 6 flagged, 0 failed | 1–18 | $0.0273 | Yes |
| `57ea30ab-4bcd-4c88-850c-a5180ead6a0a` | `TRB-JS-001`, simulated Judge B failure, then recovery | 19–27 | $0.0142 | Yes |
| `474ead55-ddd0-4ca3-ada1-f3cc0e92cf05` | Custom case `TRB-BC-001` (Julius Caesar), also with a simulated Judge B failure and recovery | 28–36 | $0.0121 | Yes |
| `0d2aafe8-6fb8-4ea2-9e84-593f3add4cbe` | `TRB-JS-001`, plain run with Gate B off | 37–44 | $0.0105 | Yes |

- **Validity:** all four ended `COMPLETED`. Each file parses with the app's own schemas, each `case_sha256` recomputes, all 28 outputs pass Gate A again, role hashes match this repository, and ledger rows add up to the stated cost. `TRB-BC-001` has `case_sha256` `c32c6e3263f575adb54e26182eac2cdd0615b7be79259536e54e5c233df0ea0a`; the others match the canonical case.
- **Simulated failure is shown indirectly:** a retry replaces the failed card, and a simulated failure sends no request, so it has no ledger row. The exports record `simulate_failure_role: judge_b_mill`, and Judge B's first call starts only after both other judges finished, which fits a manual retry.
- **NVIDIA:** the folder has no NVIDIA logs, so `ADR-009` is unchanged.

## 3. Engineering hygiene
- The six core invariants are unchanged. Every benchmark call went through `src/core/openrouter.py` and wrote a ledger row.
- **Spend:** $0.3021 in the ledger for 72 calls. OpenRouter's meter for the key rose by $0.3782 over the session. Four calls timed out and were recorded at $0, which may explain the gap. Both figures are under the $1.00 limit.
- No raw export, screenshot, or key was copied into the repository. The benchmark reports hold no prompts, replies, or keys.

## 4. Rationale & communication
- **Why `diverse_panel` ran twice:** the first run never reached the judges. After the second failure it was not tried again, because repeating until it passes would hide the failure rate.
- **Why some runs were parallel:** it saved time, and the summed worst case stayed under $1.00. Latencies may be slightly high as a result.
- **Token limits:** DeepSeek still uses up 4,096 tokens on some advocate replies and 6,144 on some audits. Retries recovered every case in this turn. Raising the advocate limit is left open, because it would change the setup that was just measured.
- **File name:** the request said `docs/BENCHMARKS.md`. The existing `docs/BENCHMARK.md` was updated instead, so there is one home for these results.

## 5. Full auditability
- **Updated:** `README.md`, `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, `docs/BENCHMARK.md`, `docs/COORDINATION_DESIGN.md`, `docs/DECISIONS.md` (`ADR-008` and `ADR-010` amendments), `docs/LESSONS_LEARNED.md` (29 and 30), `docs/ROADMAP.md`, and eight new reports in `docs/benchmarks/`.
- **Backfilled:** commit SHAs in the Turn 3.5, 3.6, 4, and 10 history files, which still said pending or named no merge commit.
- **Checked, no change needed:** `AGENTS.md`, `DESIGN_SPEC.md`, and `.env.example`.
- **`SPEC.md`, flagged and not edited:** Section 7 does not list `GET /health`, which exists and is used by the Railway health check. Nothing in it contradicts the code.
- **Known stale line, kept on request:** `ADR-009` still says the paid presets are not measured. That was true when it was written.

## Addendum — Live checks on Railway (2026-12-23 17:10 IST, branch `docs/turn-12-live-checks`)
- **Commit SHA:** `6913f21`, tag `v1.0.1`
- **Deployed build:** the live static files are stamped 11:32:02 UTC, the same second as the `v1.0.0` merge commit. `/health` returns only `{"status": "ok"}`, and the API docs are disabled on the live site, so neither shows the version.
- **Runs, all on `economy`, started through the public API at 17:06 IST:**

| Run ID | Check | Result | Ledger rows | Cost |
| --- | --- | --- | --- | --- |
| `ac002dfe-ee0a-445d-b678-b04c74c63bee` | `TRB-JS-001` with Gate B on | `COMPLETED`, 1 output clean, 6 flagged, 0 failed | 18 | $0.0276 |
| `a4b97234-252a-4fb6-a40f-1d1111f179a8` | Custom case `TRB-BC-001`, same charge sheet as the saved export | `COMPLETED`, 7 of 7 passed | 8 | $0.0099 |
| `959cc52c-16bb-4672-8538-e470a1638c06` | `TRB-JS-001` with a simulated Judge B failure | `PARTIAL_FAILURE` with `SIMULATED_FAILURE`, then `COMPLETED` after **Retry Agent** | 7 | $0.0107 |

- **Checked afterwards:** `GET /api/runs` lists all three next to run `071ca803-6e8f-413d-8182-1203b147c360`, on a database that kept its earlier rows. Each `case_sha256` recomputes, all 21 outputs pass Gate A again, and ledger rows add up to each run's cost.
- **Low credit:** two audits (Jon Snow and Judge B) first failed with `HTTP_402`: the request "would exceed your available credits given your current in-flight requests". The three runs were started together, which made this more likely. Both audits were then repeated one at a time with **Retry Audit**. No finished audit was repeated.
- **Not done:** no Human Judgment was recorded on these runs, because that decision belongs to the user.
