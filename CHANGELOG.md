# Changelog

All notable changes to **The Tribunal** are documented in this file using [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) conventions. Timestamps are recorded in IST (`UTC+05:30`).

## [Unreleased]

## [1.1.0] — 2026-12-24

### Turn 13 follow-up — 2026-12-24 00:41 IST — Live Version 2 on Railway
#### Added
- Clean live Version 2 run with Gate B on: `733a623b-92f7-41c6-a97d-abd6a6685f6b`, `COMPLETED`, 7 of 7 participants on 7 different LLMs, each on the first try, $0.0428. It has no HTTP 402 row.
- Lesson 36. No code changed.

#### Fixed
- Two earlier live Version 2 runs stopped because the live OpenRouter key was almost out of credit (HTTP 402). After the owner replaced the key, **Retry Agent** and **Retry Audit** recovered both: `59fdbd00-6a8b-488e-b8be-b441984950be` ($0.0478) and `21b5125b-cf80-4057-a09b-ae525c8cbd5f` ($0.0430). Their ledgers keep the refused calls.

#### Known limits
- HTTP 402 is not retried automatically and does not move to the fallback.
- The Gate B auditor still returns empty or cut-off replies at 6144 tokens. The clean run had one, and it recovered automatically.

### Turn 13 — 2026-12-23 23:48 IST — Version 1 and Version 2
#### Added
- The asset pack's two versions are named in the preset picker, the run header, Past Runs, `SPEC.md` Section 1.6, and `README.md`: Version 1 (`economy`, one LLM) and Version 2 (`diverse_panel`, 7 LLMs). Preset IDs are unchanged.
- `validate_assets` rejects a config where Version 1 can reach a second LLM, where two Version 2 participants can share one, or where anything except the models differs.
- Five tests, `299 passed` in total. One compares the request bodies of both versions.
- Version 1 vs. Version 2 results in `docs/BENCHMARK.md`, with eight raw reports. 109 calls, $0.3028 in the ledger.
- `GET /health` in `SPEC.md`.

#### Changed
- Version 2: Tyrion is now `qwen/qwen4-35b-a3b` and Grey Worm `x-ai/grok-4.3`. Four fallbacks are new, and all 14 models are different (`ADR-011`).
- Both versions use `low` effort, 6144 tokens and 60s for advocates, and 8192 tokens and 75s for judges. `economy` used 4096 tokens, default effort, and 45s / 60s before.
- `economy` participants fall back to the same model instead of `deepseek/deepseek-v4.1-flash-1017`.
- `free` and `frontier_judges` say in their descriptions that they are neither version. `openrouter/free` can use several LLMs in one run.
- The app version is `1.1.0`.
- Four existing tests changed. Two now use `frontier_judges` as the preset without limits of its own, and two expect the new `economy` settings.

#### Fixed
- `diverse_panel` stopped at Stage 1 in both of its Turn 12 runs. The new lineup completed both of its measured runs.

#### Known limits
- One of 21 Gate B audits returned nothing twice and is stored as failed. The auditor can still use up its 6144 tokens.
- A `frontier_judges` run with all three rulings is still missing.

## [1.0.1] — 2026-12-23

### Turn 12 follow-up — 2026-12-23 17:10 IST — Live Checks on Railway
#### Changed
- `docs/ROADMAP.md`: the custom charge sheet, simulated Judge B failure, and final tag are ticked, and a paid run with Gate B on is added. Each cites its live run ID.
- `README.md`, `ADR-010`, and the Turn 12 history file record the live runs. Lesson 31 is new.
- No code changed, so the app still reports version `1.0.0`.

#### Known limits
- The live OpenRouter key is low on credit. It refused two audits with HTTP 402 while three runs were active. Both passed on **Retry Audit**.
- `GET /health` does not report a version.

## [1.0.0] — 2026-12-23

### Turn 12 — 2026-12-23 17:00 IST — Paid Benchmarks and v1.0.0 Audit
#### Added
- Live paid results in `docs/BENCHMARK.md`, with eight raw reports in `docs/benchmarks/`: three presets with Gate B on, and order bias on `economy` and `frontier_judges`. 72 calls, $0.3021 in the ledger.
- Live evidence in `ADR-008` and `ADR-010`, and lessons 29 and 30.

#### Changed
- The version is `1.0.0` in `pyproject.toml` and the API. No other code changed.
- `README.md`, `docs/COORDINATION_DESIGN.md`, and `docs/ROADMAP.md` no longer say the paid presets are not measured.
- The first live-model Gate B check is ticked in `docs/ROADMAP.md`. The live-site checks for a custom charge sheet and a simulated failure stay open, because the live app has no such run.

#### Fixed
- Four history files still had pending or missing commit SHAs.

#### Known limits
- `diverse_panel` stopped at Stage 1 in both live runs, so its judges are not measured.
- `frontier_judges` lost Judge A to timeouts in its only full run.
- A paid call that times out is recorded at $0, although the provider may bill it.

### Turn 11 follow-up — 2026-12-23 — Sync `DESIGN_SPEC.md`
#### Changed
- `DESIGN_SPEC.md` now describes **Retry Audit**, the Gate B status in the run header, and the Past Runs badge, with the owner's approval. This closes the second known limit of Turn 11. No code changed.
- Backfilled the Turn 11 SHAs `1329a21` / `035bccb`.

### Turn 11 — 2026-12-23 16:20 IST — Gate B Token Budget, Status Pill, and Restricted Audit Retry
#### Fixed
- Gate B audits on reasoning models could spend their whole output budget on hidden reasoning and return empty or cut-off JSON. Every preset now gives `gate_b_auditor` `max_tokens: 6144` and `timeout_s: 60` (`ADR-010`).
- `EMPTY_RESPONSE_CONTENT` and `GATE_B_PARSE_ERROR` messages now include `finish_reason`, on the card and in the log. `length` is explained as a token-limit cut-off.

#### Added
- `POST /api/runs/{run_id}/retry-audit/{role_id}` and a **Retry Audit** button, only for audits that failed to execute. A passed or flagged audit returns HTTP 400.
- A Gate B status pill in the run header, and a `Gate B` badge in Past Runs. `GET /api/runs` already returned `gate_b_enabled`; a test now covers it.
- Optional `max_tokens` and `reasoning_max_tokens` per model selection. Config loading rejects `reasoning_max_tokens` together with `reasoning_effort`.
- 33 tests, `ADR-010`, and lessons 27 and 28.

#### Changed
- The client's built-in Gate B defaults match the config (6144 tokens, 60s). Two test assertions that pinned the old limits now expect the new ones.
- Audit retries also check the run cap before starting, and share the limit of 20 retries per hour with agent retries.
- `SPEC.md` covers these three additions, with the owner's approval. No invariant changed.
- Backfilled the Turn 10 SHAs `7cb618d` / `e448992`.

#### Known limits
- No live model call was made in this turn.
- `DESIGN_SPEC.md` does not list the new control and status yet, because changing it needs separate approval.

### Turn 10 — 2026-12-23 15:45 IST — Revert the NVIDIA Presets and Close Out
#### Removed
- Everything Turn 9 added to the code: the three `nemotron_*` presets, the NVIDIA client path, `ALLOW_PAID_PRESETS`, and 39 tests (revert `fcae1e4`). OpenRouter is the only model provider again (`ADR-009`).

#### Changed
- The Turn 9 history file, change log entry, and lesson 25 are kept, with the turn marked as reverted. Lesson 26 is new.
- `README.md` and `docs/ROADMAP.md` record the first complete live run. They still said none existed.
- `SPEC.md` no longer says per-model fallback prices are planned for Turn 7. They are not implemented.
- Backfilled the Turn 8 follow-up SHAs `d2aea2c` / `9d04239` and the Turn 9 SHAs `136aa8b` / `eeb4289`.

#### Fixed
- The `README.md` tip for skipping a dead pip mirror did not work. pip needs lowercase `nul` on Windows, and `/dev/null` elsewhere.

#### Known limits
- Paid presets, order bias, and Gate B on live models are still not measured.

### Turn 09 — 2026-12-23 00:25 IST — Nemotron Presets on NVIDIA NIM and a Paid-Preset Gate (reverted in Turn 10)
#### Added
- Presets `nemotron_bolt`, `nemotron_lightning`, and `nemotron_super`: $0, NVIDIA NIM only, one Nemotron 3.5 model each (`ADR-009`).
- NVIDIA dispatch in `src/core/openrouter.py`, with `NVIDIA_API_KEY` and `NVIDIA_BASE_URL`. A missing key fails with `MISSING_NVIDIA_API_KEY`.
- Optional model fields: `provider`, `fallback_provider`, `reasoning_budget`, `chat_template_kwargs`, `fallback_reasoning_effort`, and `fallback_reasoning_budget`.
- `ALLOW_PAID_PRESETS` (default `true`). `GET /api/models` reports `available` and `unavailable_reason` for each preset.
- `nvapi-` keys are redacted from logs and errors, and `pre_commit_check` blocks them.
- 39 tests in `tests/test_nvidia_and_presets.py`, and lesson 25.

#### Changed
- `POST /api/runs` and the retry endpoint return HTTP 400 for an unavailable preset. Without `OPENROUTER_API_KEY`, a `free` run is refused instead of created and failed.
- The preset selector disables unavailable presets and shows why. Gate B starts off on all four free presets.
- `smoke_openrouter` and `run_benchmarks` ask for the key that the chosen preset needs.
- Two assertions that named the old preset list and the old Gate B rule now expect the new ones. None was removed.
- Backfilled the Turn 8 follow-up SHAs `d2aea2c` / `9d04239`.

#### Known limits
- No live NVIDIA call has been made. Request shapes come from NVIDIA's public API reference and are tested against mocks.
- The hosted reference for Nemotron Lightning does not list `response_format`. If NVIDIA rejects it, `nemotron_lightning` and the fallback of the other two presets fail with `HTTP_400`.

### Turn 08 follow-up — 2026-12-22 22:03 IST — Retry Empty Replies Once
#### Changed
- An empty HTTP 200 reply (`EMPTY_RESPONSE_CONTENT`) from the primary model is retried once on the primary, with its own `RETRIED` ledger row. A second empty reply fails loudly, and the fallback is not used.
- `SPEC.md` describes the per-preset `timeout_s` override. `AGENTS.md` names Railway and Neon, with Render still supported.
- 4 tests. Backfilled Turn 8 SHAs `0008f9e` / `96d7e5a`.

#### Fixed
- An agent's token and cost totals now include retried calls that were billed, so they match the ledger.

### Turn 08 — 2026-12-22 21:57 IST — Live Free-Preset Fix and Submission Close-Out
#### Added
- Optional `timeout_s` on each model selection in `config/models.json` (above 0, at most 120). Without it, the 45/60/30s defaults apply, so paid presets are unchanged.
- `README.md`: live URL, live stack, and a quick verification guide.
- 4 tests and lesson 24.

#### Changed
- `free` preset: `openrouter/free` is now the primary and `z-ai/glm-5.3:free` the fallback, because the live site had 27 of 27 GLM calls refused with HTTP 429. Timeouts are 75s for Advocates and Judges and 60s for Gate B.
- Tests that named the old `free` models now expect the new ones. No assertion was removed.
- `ADR-002` and `ADR-006` amended with the live setup and evidence. Backfilled Turn 7b SHAs `affbf67` / `f2a6485`.

#### Known limits
- No live run has used the new settings yet. In the first live run, `openrouter/free` passed 3 of 9 requests.
- An empty HTTP 200 reply still fails an agent at once, without trying the fallback.

### Turn 07b — 2026-12-22 21:11 IST — Container Image and Railway Config
#### Added
- `Dockerfile`: `python:3.12-slim`, non-root `appuser`, one worker, and `PORT` with a default of 8000.
- `.dockerignore`: keeps `.env` files, local data, logs, and tests out of the build.
- `railway.json`: builds the `Dockerfile`, checks `/health`, and restarts on failure.
- 3 tests. Backfilled Turn 7 SHAs `555bdfb` / `1323e4f`.

#### Known limits
- The image has not been built with Docker, and nothing is deployed on Railway yet.
- `railway.json` cannot hold variables. Set `OPENROUTER_API_KEY`, `DATABASE_URL`, `TRUSTED_PROXY_HOPS`, and `DISABLE_OPENAPI_DOCS` in Railway. Without `DATABASE_URL`, the app uses SQLite inside the container and loses all runs on each deploy.

### Turn 07 — 2026-12-22 20:51 IST — Security Headers, PostgreSQL Readiness, and Render Blueprint
#### Added
- `Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy` on every response, including 413 and 500 errors. `Cache-Control: no-cache` on `/` and `/static/*`.
- `DISABLE_OPENAPI_DOCS`: `true` removes `/docs`, `/redoc`, and `/openapi.json`.
- `render.yaml`: one free web service and one free PostgreSQL database.
- A sweep every 180s that fails interrupted runs which were too recent to recover at startup.
- 32 tests and lesson 23.

#### Changed
- Gate B starts off on the `free` preset and on for paid presets, until the user sets the checkbox. The API default is still on.
- `recover_interrupted_runs()` skips runs updated in the last 180s, so an overlapping deploy cannot fail a live run. Crash-recovery tests now backdate their runs; no assertion changed.
- `get_spend_summary` sums in SQL instead of loading every ledger row.
- PostgreSQL connections time out after 10s.
- Backfilled Turn 6 SHAs `dc39661` / `d679ce7`.

#### Fixed
- A NUL character in a Charge Sheet returns HTTP 422. PostgreSQL would have refused it with a 500.

#### Known limits
- Not tested against a live PostgreSQL server or on Render.
- With the docs enabled, as they are locally, the strict CSP blocks the CDN files that `/docs` needs, so the page stays blank. `/openapi.json` still works.

### Turn 06 — 2026-12-22 16:14 IST — Gate B Auditor, `diverse_panel`, and Benchmark Harness
#### Added
- `src/core/gate_b.py`: six semantic checks on each output that passed Gate A, with isolated prompts and a strict parser. Audits run after the judges and never change a verdict or run status.
- Run status `RUNNING_GATE_B`, SSE event `gate_b_result`, and `<role_id>:gate_b` ledger rows, listed apart from agents in the Budget view.
- Gate B states on every card: passed, flagged, failed, running, waiting, off, skipped, and not recorded.
- `diverse_panel` preset: seven vendors, same-vendor fallbacks, and a DeepSeek auditor.
- `src/scripts/run_benchmarks.py` (`order-bias`, `presets`), authored briefs in `assets/benchmarks/`, and `docs/BENCHMARK.md`.
- `max_http_calls` on `OpenRouterClient`, which refuses further requests with `CALL_LIMIT_REACHED`.
- 49 tests, `ADR-008`, and lessons 18–22.

#### Changed
- `Retry-After` waits now get up to 0.75s of jitter, added after the clamp (8.75s at most).
- Paid Gate B audits reserve $0.005 instead of $0.02.
- `reasoning_effort: "low"` for the auditor on `economy` and `frontier_judges`.
- `tests/test_failure_modes.py`: runs that test the 7-agent core now set `gate_b_enabled: false`. No assertion was removed or loosened.
- `SPEC.md`, `DESIGN_SPEC.md`, `docs/COORDINATION_DESIGN.md`: Gate B timing and checks, preset list, and the note that a reached cap pauses every preset, including `free`.
- Backfilled Turn 5 SHAs `b58e19d` / `43c0126`.

#### Fixed
- A missing API key is reported as its own error code instead of `UNEXPECTED_ERROR`.

#### Decay Audit fixes (20:41 IST)
- A crash after the judges settled but before `RUNNING_GATE_B` now records the due audits as `INTERRUPTED`, also when a judge had failed.
- Crash recovery in Stage 1 keeps `BUDGET_EXCEEDED` instead of overwriting it with `FAILED_STAGE_1`.
- `run_benchmarks presets` reports a budget stop, exits 1, and counts only agents whose requests were sent.
- A budget-blocked audit shows 0 attempts instead of 1.
- The auditor prompt's example mixes `true` and `false`, so it does not lean toward passing.
- Corrected claims in the UI, code comments, and docs: when audits can use up a judge's budget, which presets share the auditor's model, and how firm the cost caps are. `SPEC.md` now says failed audits are permanent.
- `SPEC.md`, `DESIGN_SPEC.md`, `docs/COORDINATION_DESIGN.md`, and `docs/LESSONS_LEARNED.md`: wording synced with the code and UI.
- Ten deferred items are listed under Turn 7 in `docs/ROADMAP.md`.

#### Verified
- 218 offline tests, 0 warnings; 29 deliberate breakages caught before the audit; all 6 new or extended audit tests fail on the pre-audit source; browser pass under a strict CSP with no violations.
- One live `free` order-bias run, **partial**: 12 calls, 9 HTTP 429s, 2 timeouts, 1 verdict, $0.

#### Known limits
- Order bias and all paid presets are not measured. Gate B has not been run against a live model.
- A run with Gate B on needs at least 14 calls, about 3 runs a day on a 50-request free quota.

### Turn 05 — 2026-12-22 15:36 IST — Single-Origin Frontend UI
#### Added
- `src/static/index.html`, `styles.css`, `app.js`, `favicon.svg`: the full Tribunal UI, with no build step and no external assets.
- `/static` mount in `src/api/app.py`. `GET /` still serves `index.html`.
- Case summary and JSON editor, preset, Gate B and failure-test controls, live SSE tracker with the Gate A barrier, Protocol and Budget views, single-agent retry, human judgment, JSON downloads, and a past-runs drawer.
- `tests/test_frontend_ui.py`: 33 tests covering asset serving, path traversal, forbidden DOM sinks, external URLs, verdict-synthesis and mean-latency labels, and constants shared with the backend.
- `ADR-007`, and lesson 17 on closing `EventSource`.

#### Changed
- `tests/test_failure_modes.py`: the assertion that `/` has no `<script` now requires exactly one external same-origin script with an empty body and no inline handlers.
- `AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`: only the lines that contradicted the approved plan (Tailwind CDN, verdict position, Judge B-only failure test).
- `README.md`: current status, run command, and test count. It still described Turn 3.5.
- Backfilled Turn 4.1 SHAs `7a28941` / `bcf8f8d`.

#### Verified
- 169 offline tests, 0 warnings. Browser pass against an offline stub under `default-src 'self'` with no violations.

#### Known limits
- No live model calls this turn, so four parallel free-tier advocates remain untested.
- Gate B is stored but not run until Turn 6.

### Turn 04.1 — 2026-12-22 15:10 IST — Free Preset on `z-ai/glm-5.3:free` and HTTP 429 Backoff
#### Added
- `src/core/openrouter.py`: up to 2 waits and retries on the primary model after HTTP 429, before the single fallback attempt. Waits follow a clamped `Retry-After`, otherwise jittered exponential backoff. `sleep_fn` is injectable for tests.
- OpenRouter's redacted 429 reason, including the upstream provider's message, is logged at `WARNING`.

#### Changed
- `config/models.json`: all `"free"` roles use `z-ai/glm-5.3:free` with `reasoning_effort: "low"`, replacing Nemotron, which truncated its JSON and exceeded the 45s limit.
- Tests check the reasoning setting on `"free"` advocates and judges, and its absence on the paid presets.
- `docs/DECISIONS.md` and `docs/LESSONS_LEARNED.md`: recorded the live model diagnostic.

#### Verified
- 136 offline tests, 0 warnings. The live smoke call passed on `z-ai/glm-5.3:free` after two upstream 429s, with 3 ledger rows and $0 cost.

#### Known limits
- Parallel seven-role runs on the free tier are not yet tested live, and `openrouter/free` has timed out in both live attempts.

### Turn 04 (Critic hardening) — 2026-12-22 14:50 IST — Fixes for Audit Findings B1–B5 and I1–I10
#### Added
- `src/core/text_safety.py`: `sanitize_text_for_db` strips NUL and replaces lone surrogates before persistence.
- `src/api/body_limit.py`: ASGI middleware returning `413` for `/api/*` bodies over 64 KB, including chunked bodies.
- Startup and shutdown recovery of interrupted runs (`INTERRUPTED`), `PERSISTENCE_ERROR` rows for unsavable results, and retry of agents stranded in a terminal run.
- In-flight budget reservations (`paid_call_reservation_usd`, default `$0.02`) and a token-based cost estimate when a paid model omits `usage.cost`.
- Retry rate limit (`20`/IP/hour) and `402` pre-check on `POST /api/runs/{run_id}/retry/{role_id}`.
- 62 test cases, including regressions for every finding (119 total).

#### Changed
- `ChargeSheet`: size limits on every field; `allowed_verdicts` accepts 2–10 labels from a safe character set and is JSON-encoded in judge prompts.
- `OpenRouterClient`: exactly one ledger row per dispatched call, including `CANCELLED`; total request deadline; actual returned model on HTTP 200 errors; strict `OPENROUTER_BASE_URL` validation; redaction before truncation.
- SSE: queues are registered inside the generator, and streams of runs with no active task close after the snapshot.
- Rate limiting: `TRUSTED_PROXY_HOPS` replaces `TRUST_PROXY_HEADERS` (`true` still maps to `1`), reading the client IP from the right; idle buckets are evicted and capped at 10,000; `.env` loads first.
- `POST /api/runs/{run_id}/human-judgment` returns `409` before deliberation finishes.
- Database errors no longer expose SQL through the API, and engines set `hide_parameters=True`.
- `smoke_openrouter` accepts `--preset` and defaults to `free` instead of the paid `economy` preset.
- Documented budget-failure precedence, the `"free"` default preset, and single-worker deployment in `SPEC.md` and `docs/COORDINATION_DESIGN.md`.

### Turn 04 — 2026-12-22 01:02 IST — 2-Stage Orchestrator, FastAPI Backend, SSE Streaming & Free-Tier Preset
#### Added
- `src/core/analytics.py`: pure Pydantic analytics module (`AgentBudgetBreakdown`, `LatencyDistribution` with `min_ms`/`median_ms`/`p95_ms`/`max_ms` and no `mean_ms`, `LedgerEntryView`, `BudgetMetrics`, `compute_percentile`, `compute_latency_distribution` excluding `BUDGET_BLOCKED`, and `Decimal`-summed `compute_budget_metrics`).
- `src/core/orchestrator.py`: typed exceptions (`RunNotFoundError`, `RoleNotFoundError`, `RunConflictError`), status/role constants (`TERMINAL_RUN_STATUSES`, `ACTIVE_AGENT_STATUSES`, `ALL_ROLE_IDS`), bounded drop-oldest `RunEventBus` (`maxsize=256`), and `TribunalOrchestrator` enforcing parallel Stage 1 fan-out, DB-verified Gate A barrier, DB-reconstructed Stage 2 judge fan-out, loud failure persistence (`SIMULATED_FAILURE`/`BUDGET_EXCEEDED`/`UNEXPECTED_ERROR` with `redact_secrets`, `gate_b_result_json=None`), `retry_agent` (preserving `simulate_failure_role`), `wait_for_run`, and `shutdown` with zero SQLAlchemy sessions held across `await`.
- `src/api/` (`__init__.py`, `app.py`, `rate_limit.py`, `routes.py`, `schemas.py`): side-effect-free `create_app` factory and `app` with lifespan teardown (`orchestrator.shutdown()` -> owned `OpenRouterClient.aclose()` -> owned engine `dispose()`), thread-safe `SlidingWindowRateLimiter` (`10/3600s`, `Retry-After`, optional `TRUST_PROXY_HEADERS`), `StrictBaseModel` paired `protocol` + `budget` response contracts (zero verdict synthesis or `mean_ms` fields), and endpoints (`GET /health`, `GET /`, `GET /api/cases/canonical`, `GET /api/models`, `GET /api/runs`, `POST /api/runs` with pre-run `402` guard creating zero phantom DB/ledger rows, `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/stream` subscribe-before-snapshot SSE, `POST /api/runs/{run_id}/retry/{role_id}`, `POST /api/runs/{run_id}/human-judgment`).
- `src/static/index.html`: minimal script-free placeholder page linking `/health`, `/docs`, `/api/cases/canonical`, `/api/models`, and `/api/runs` (full UI scheduled for Turn 5).
- `tests/test_failure_modes.py`: 12 offline mocked async tests (`httpx.MockTransport`, `sqlite:///:memory:`, `ASGITransport`) covering full 7-agent `"free"` happy path, fallback returned-model capture, Stage 1 failure barrier + targeted retries, `simulate_failure_role="judge_b_mill"` partial failure + recovery (incl. preservation across Stage 1 retry), pre-run `402` & mid-run budget caps, prompt-injection/SQLi safety, SSE streaming, human judgment validation (incl. custom verdicts), IP rate limiting + `trust_proxy_headers`, and basic/error routes.
- `docs/DECISIONS.md`: appended `ADR-006: Zero-Cost OpenRouter Free-Tier Default & Base URL Override`.
- `docs/history/2026-12-22_0102_turn-04_orchestrator-api.md`: 5-heading Merge-Readiness Pack record for Turn 04.

#### Changed
- `src/core/schemas.py`: added `reasoning_effort: Literal["low", "medium", "high"] | None = None` to `ModelSelection`.
- `config/models.json`: added `"free"` preset (`nvidia/nemotron-3.5-super-vl:free` advocates & Gate B, `z-ai/glm-5.3:free` judge with `reasoning_effort: "low"`, `openrouter/free` fallback) alongside existing `"economy"` and `"frontier_judges"`.
- `.env.example`: added commented `OPENROUTER_BASE_URL=` optional override documentation.
- `src/core/openrouter.py`: added `DEFAULT_OPENROUTER_COMPLETIONS_URL`, stage token defaults (`4096`/`8192`/`4096`), `_resolve_completions_endpoint` (`INVALID_BASE_URL` on bad scheme/host), `base_url` env/arg override, `max_tokens` stage-default resolver, idempotent `async def aclose()`, optional `reasoning.effort` payload field (omitted when `None`), actual returned `model` capture into `RawLLMResponse` and ledger writes, and keyword-only `on_status` emitting `RUNNING`/`VALIDATING`/`RETRYING`.
- `src/scripts/validate_assets.py` & `tests/test_assets.py`: updated expected presets to `{"free", "economy", "frontier_judges"}` and added `"free"` slug & `reasoning_effort == "low"` assertions.
- `tests/test_db_and_openrouter.py`: updated judge `max_tokens` assertion from `4096` to `8192` and added 4 tests for `reasoning_effort`, `OPENROUTER_BASE_URL` override/validation, actual returned `model` ledger capture, and `on_status` retry sequence.
- `docs/AUDIT_TRAIL.md` & `docs/ROADMAP.md`: backfilled Turn 3.6 commit SHA `c0cd650` and logged Turn 04 (`[x]`, branch `turn-4-orchestrator-api`, SHA `PENDING`).

#### Verified
- `git branch --show-current`: `turn-4-orchestrator-api` (exit `0`)
- `.venv\Scripts\python.exe -m ruff check src tests`: `All checks passed!` (exit `0`)
- `.venv\Scripts\python.exe -m mypy --strict src`: `Success: no issues found in 23 source files` (exit `0`)
- `.venv\Scripts\python.exe -m pytest -v`: `57 passed, 2 warnings in 2.96s` (exit `0`; non-blocking `StarletteDeprecationWarning` on `HTTP_422_UNPROCESSABLE_ENTITY` in `src/api/routes.py`)
- `.venv\Scripts\python.exe -m src.scripts.validate_assets`: `All 9 asset checks passed.` (`3 presets`, exit `0`)
- `.venv\Scripts\python.exe -m src.scripts.pre_commit_check`: `PASS` on Staged Secret Scan (0 staged files), `ruff`, `mypy --strict`, and `validate_assets` (exit `0`)

### Turn 03.6 — 2026-12-22 00:32 IST — Checkpoint Fix: `README.md` & `CLAUDE.md`
#### Added
- `README.md` (67 lines): concise, audience-scoped entry point for course reviewers and engineers covering overview, Python 3.12 setup (`--retries 1 --timeout 3` pip note + `.env.example` copy), Windows/Unix verification commands (`validate_assets`, `pytest -v`, `mypy --strict src`, `ruff check src tests`, `pre_commit_check`, manual `smoke_openrouter`), truthful Turn 1–3.5 build status, and navigation table linking all 9 governance/design docs.
- `CLAUDE.md`: minimal adapter importing `@AGENTS.md` and pointing to `docs/LESSONS_LEARNED.md` with zero duplicated rules.
- `docs/history/2026-12-22_0032_turn-03-6_readme-and-claude-md.md`: 5-heading Merge-Readiness Pack record for Turn 3.6.

#### Changed
- `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`: backfilled Turn 3.5 commit SHA `9c5946a` and logged Turn 3.6 (`[x]`, SHA `PENDING`).

#### Verified
- `.venv\Scripts\python.exe -m ruff check src tests`: `All checks passed!` (exit `0`)
- `.venv\Scripts\python.exe -m mypy --strict src`: `Success: no issues found in 16 source files` (exit `0`)
- `.venv\Scripts\python.exe -m pytest -v`: `41 passed in 0.73s` (exit `0`)
- `.venv\Scripts\python.exe -m src.scripts.validate_assets`: `All 9 asset checks passed.` (exit `0`)
- `.venv\Scripts\python.exe -m src.scripts.pre_commit_check`: `PASS` on Staged Secret Scan (0 staged files), `ruff`, `mypy --strict`, and `validate_assets` (exit `0`)

### Turn 03.5 — 2026-12-22 00:09 IST — Checkpoint Polish, Linter Gate & Pre-Orchestration Coordination Design
#### Added
- `pyproject.toml`: added `ruff>=0.14.0` to `[project.optional-dependencies] dev` (installed `ruff-0.17.8` in `.venv`) plus `[tool.ruff]` (`target-version = "py312"`, `line-length = 100`, `exclude = [".venv", "data", "reference"]`) and `[tool.ruff.lint]` (`select = ["E", "W", "F", "I", "B"]`).
- `docs/LESSONS_LEARNED.md`: 7 reusable, generalizable engineering rules distilled from Turns 1–3.
- `docs/COORDINATION_DESIGN.md`: 5-part pre-orchestration multi-agent coordination design (workflow patterns, sealed context boundaries, typed contracts/SSE progress watching, 4 failure-dispatch choices, expected cost/gain).
- `src/scripts/pre_commit_check.py`: staged Git blob scanner (`.env` variants excluding `.env.example`, OpenRouter key pattern `sk-or-v1-[A-Za-z0-9._-]{10,}` across non-test text files) plus `ruff`, `mypy --strict src`, and `validate_assets` runner via `sys.executable`.
- `tests/test_pre_commit.py`: 3 unit tests covering fake OpenRouter token detection, `.env`/`.env.example` rules, and clean/binary/test-path exemptions.
- `docs/history/2026-12-22_0009_turn-03-5_checkpoint-polish.md`: first turn history record using the 5-heading Merge-Readiness Pack format.

#### Changed
- `SPEC.md`: inserted Section 1.5 (Stated User Model, Stakeholders, Out-of-Scope, Architectural Fixed Points incl. paired `Protocol` + `Budget` artifacts and `min`/`median`/`p95`/`max` latency, 4 Prompt-Injection Bounds, Known Pitfalls); preserved Sections 2–7 untouched.
- `AGENTS.md`: added single-client/one-home/append-only invariant bullet (Section 1), `LESSONS_LEARNED.md` + branch-per-turn bullets (Section 3), and `ruff`, `pre_commit_check`, and 5-heading Merge-Readiness Pack requirements (Section 4).
- `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`: backfilled Turn 3 commit SHA `cbbe085`, added Turn 3.5 (`[x]`), and updated Turns 4–8 (per-turn branches, `protocol`+`budget` artifacts, latency distribution, Stage 3 `diverse_panel` 1→2→7, Turn 6 Whole-Codebase Decay Audit).
- Lint cleanup across `src/core/context_builder.py`, `src/core/gate_a.py`, `src/core/logging.py`, `src/core/openrouter.py`, `src/db/repository.py`, `src/scripts/smoke_openrouter.py`, `src/scripts/validate_assets.py`, `tests/test_assets.py`, `tests/test_db_and_openrouter.py`, `tests/test_gate_a.py`, and `tests/test_isolation.py` with zero behavior change (line wrapping, `I001` import sorting, unused imports `LedgerEntryRecord`/`RunRecord` removed from `tests/test_db_and_openrouter.py`, `B010` replaced with direct attribute assignment + `# type: ignore[attr-defined]`).

#### Verified
- `.venv\Scripts\python.exe -m ruff check src tests`: `All checks passed!` (exit `0`)
- `.venv\Scripts\python.exe -m mypy --strict src`: `Success: no issues found in 16 source files` (exit `0`)
- `.venv\Scripts\python.exe -m pytest -v`: `41 passed in 1.15s` (exit `0`)
- `.venv\Scripts\python.exe -m src.scripts.validate_assets`: `All 9 asset checks passed.` (exit `0`)
- `.venv\Scripts\python.exe -m src.scripts.pre_commit_check`: `PASS` on Staged Secret Scan (0 staged files), `ruff`, `mypy --strict`, and `validate_assets` (exit `0`)

### Turn 03 — 2026-12-18 02:20 IST — Runtime Debug Logger, Database & Financial Ledger, OpenRouter Client
#### Added
- `src/core/logging.py`: structured rotating file (`logs/tribunal.log`, `DEBUG`) and console (`INFO`) logger (`configure_logging`, `get_logger`) with `_tribunal_managed` handler tagging so `pytest` `caplog` is preserved, plus `REDACTED_MARKER`, `redact_secrets`, `SecretRedactionFilter`, and `RedactingFormatter` scrubbing `OPENROUTER_API_KEY`, `Authorization: Bearer ...`, and `sk-or-...` tokens across log records and `exc_info` tracebacks (board #6).
- `src/db/` (`__init__.py`, `models.py`, `session.py`, `repository.py`): sync SQLAlchemy 2.0 ORM (`UTCDateTime`, `Base`, `CaseRecord`, `RunRecord`, `AgentOutputRecord` with `(run_id, role_id)` uniqueness, `LedgerEntryRecord`, `HumanJudgmentRecord`), `DATABASE_URL` normalization (`postgres://`/`postgresql://` -> `postgresql+psycopg://`), SQLite directory creation and WAL/FK pragmas (`StaticPool` for `:memory:`), `session_scope`, transactional `record_ledger_entry` syncing `RunRecord.total_cost_usd`, and `get_spend_summary` (`SpendSummary`) using `Decimal` arithmetic for 80% alert / 100% cap checks over UTC day boundaries (board #6).
- `src/core/openrouter.py`: async `OpenRouterClient` (`chat_completion`, `call_advocate`, `call_judge`), `resolve_model_selection`, typed exceptions (`OpenRouterError`, `BudgetExceededError`, `OpenRouterConfigError`, `OpenRouterTransportError`, `OpenRouterResponseError`), and `RawLLMResponse` / `AgentCallResult` dataclasses enforcing zero open DB sessions across `await` via short-lived `session_factory` scopes, pre-call `BUDGET_BLOCKED` guard (`0` HTTP calls), `X-Title: The Tribunal`, `usage={"include": True}`, `response_format={"type": "json_object"}`, `max_tokens=4096`, temps `0.3`/`0.1`, timeouts `45.0s`/`60.0s`/`30.0s`, single fallback on `429`/`502`/`503`/`504`/timeout/transport errors (no fallback on `4xx`), defensive `usage.cost=None` fallback (`WARNING` + `0.0`), and 1-to-1 deferred ledger writes with bounded (`max_retries=2`) violation-only Gate A retries without echoing invalid assistant responses (board #7).
- `src/scripts/smoke_openrouter.py`: manual-only live OpenRouter smoke check CLI (`python -m src.scripts.smoke_openrouter`, never imported/run by pytest), ready pending `.env` `OPENROUTER_API_KEY` (board #7).
- `tests/test_db_and_openrouter.py`: 12 mocked unit tests (in-memory SQLite, `httpx.MockTransport`, `tmp_path`; zero live API calls) verifying URL normalization, secret redaction in logs/tracebacks, ORM CRUD & UTC `get_spend_summary`, 80%/100% budget guards, OpenRouter request contract & `usage.cost=None` fallback, model fallback & non-retryable `401`, bounded Gate A retries without assistant echo, and combined 1-to-1 ledger accuracy (`3` HTTP calls == `3` ledger rows) (board #8).

#### Changed
- Backfilled Turn 2 commit SHA `c9e1a04` in `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`.
- Checked off Turn 3 in `docs/ROADMAP.md` with mocked unit test pass status (`38 passed`) and manual `src/scripts/smoke_openrouter.py` readiness pending `.env` key.

#### Verified
- Independent Turn 3 audit and verification suite in board #9 (plus `mypy` across test file in #8):
  - `.venv\Scripts\python.exe -m mypy --strict src`: `Success: no issues found in 15 source files` (and `Success: no issues found in 16 source files` with `tests/test_db_and_openrouter.py` in #8).
  - `.venv\Scripts\python.exe -m pytest -v`: `38 passed in 2.14s` (`12` in `tests/test_db_and_openrouter.py`, `8` in `tests/test_assets.py`, `11` in `tests/test_gate_a.py`, `7` in `tests/test_isolation.py`).
  - `.venv\Scripts\python.exe -m src.scripts.validate_assets`: `All 9 asset checks passed.`
  - `git status --short` (pre-docs verification snapshot): confirmed only the 5 new Turn 3 implementation/test entries, with `logs/` containing only `.gitkeep` and `data/` absent.

### Turn 02 — 2026-12-18 01:46 IST — Isolated Context Builder, Gate A Validators & Unit Tests
#### Added
- `src/core/assets.py`: typed asset loaders (`LoadedAsset`, `AssetBundle`) and cross-OS canonical SHA-256 hashing (`compute_canonical_sha256`).
- `src/core/context_builder.py`: signature-enforced `build_advocate_messages` and `build_judge_messages`, Stage 1 barrier enforcement, `brief_order` permutation control, RFC-8259-safe XML fence escaping (`\u003c`/`\u003e`), and `build_advocate_isolation_proof` / `build_judge_isolation_proof` audit wrappers.
- `src/core/gate_a.py`: `GateAViolation`, `GateAResult`, `validate_advocate_brief`, `validate_judge_ruling`, and fence-stripping safe parsers `parse_and_validate_advocate` / `parse_and_validate_judge` enforcing 1-sentence positions, 120-word closings, `F#` grounding, `question_analysis` completeness, Arendt banned phrases, Mill numeric bans, thinker impersonation bans, and `TRB-JS-001` hindsight/book-entity filters.
- `tests/test_isolation.py` and `tests/test_gate_a.py`: 18 new unit tests covering structural isolation, blind-spot suppression, XML breakout neutralization, isolation proofs, and every Gate A positive/negative boundary.
- `docs/ROADMAP.md`: master 8-turn build roadmap synced with Dec 22 Checkpoint and Dec 24 Final deadlines.

#### Changed
- Updated `AGENTS.md` Section 4 to require checking off completed turns in `docs/ROADMAP.md`.
- Backfilled Turn 1 commit SHA `b26ace2` in `docs/AUDIT_TRAIL.md`.

#### Verified
- `mypy --strict src`: 0 issues across 8 source files.
- `pytest -v`: 26 passed in 0.25s.
- `python -m src.scripts.validate_assets`: all 9 asset checks passed.

### Turn 01 — 2026-12-18 01:32 IST — Project Scaffold & Canonical Versioned Assets
#### Added
- Repository governance and specification files: `AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`, `docs/DECISIONS.md`, `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, and `docs/history/2026-12-18_0132_turn-01_scaffold-and-assets.md`.
- Python 3.11+ project scaffold (`pyproject.toml`, `.gitignore`, `.env.example`, `logs/.gitkeep`, `src/__init__.py`, `src/core/__init__.py`, `src/scripts/__init__.py`).
- Canonical Jon Snow case asset `assets/cases/trb-js-001.json` transcribed verbatim from `ASSET 01` with indexed facts `F1`–`F8` and 6 open questions.
- Versioned advocate profiles under `assets/roles/advocates/` (`jon_snow.v1.json`, `tyrion_lannister.v1.json`, `daenerys_targaryen.v1.json`, `grey_worm.v1.json`) with `inject_blind_spots_into_prompt: false` and `grey_worm`'s `hindsight_guard_note`.
- Versioned judge profiles under `assets/roles/judges/` (`judge_a_kant.v1.json`, `judge_b_mill.v1.json`, `judge_c_arendt.v1.json`) with structured `books`, `mandatory_questions`, `ruling_instructions`, and `hard_rules`.
- Model routing & financial ceiling config in `config/models.json` (`economy` and `frontier_judges` presets plus `role_overrides` and `$0.15`/`$1.00`/`$4.00` caps).
- Strict Pydantic v2 models in `src/core/schemas.py`, asset validator CLI in `src/scripts/validate_assets.py`, and Turn 1 unit tests in `tests/test_assets.py`.

#### Changed
- Renamed default local Git branch from `master` to `main`.
- Extended `SPEC.md` Section 2 with optional `type_of_judgment` and `note_to_judges` fields on `ChargeSheet`.
- Extended `AGENTS.md` Section 4 to mandate updating `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, and `docs/history/` at the end of every build turn.

#### Verified
- `mypy --strict src`: 0 issues across 5 source files.
- `pytest -v`: 8 passed in 0.11s.
- `python -m src.scripts.validate_assets`: all 9 asset checks passed.
