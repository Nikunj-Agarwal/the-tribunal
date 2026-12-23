# ROADMAP.md — The Tribunal End-to-End Build Plan

**Course:** Agentic Software Engineering (Plaksha University, Dec 2026)  
**Repo:** `https://github.com/Nikunj-Agarwal/the-tribunal`  
**Stack:** Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 (SQLite local / Neon PostgreSQL prod) · OpenRouter · Single-Origin HTML/CSS/JS  
**Budget Guard:** $5.00 OpenRouter key → hard server cap at $4.00 lifetime / $1.00 daily / $0.15 per run  

## Milestones
- **Checkpoint (22 Dec, 12:00 IST):** Public repo with `SPEC.md`, `DESIGN_SPEC.md`, `AGENTS.md`, `docs/DECISIONS.md`, `docs/AUDIT_TRAIL.md`, verified core engine + DB/OpenRouter ledger, and clean commit history.
- **Final Submission (24 Dec, 23:59 IST):** Deployed live web app on Railway + public repo with full audit trail, verification suite, and HR model benchmark.

---

## Turn-by-Turn Execution Plan

- [x] **Turn 1 — Scaffold, Specs, Canonical Assets & Audit Trail** *(Commit `b26ace2`)*
  - Repo setup, `AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`, `docs/DECISIONS.md`, `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, `docs/history/`.
  - Verbatim `TRB-JS-001` Charge Sheet (`F1–F8`), 7 versioned role JSONs, `config/models.json`, Pydantic v2 schemas, `validate_assets.py`.

- [x] **Turn 2 — Isolated Context Builder, Gate A Validators & Unit Tests** *(Commit `c9e1a04`)*
  - `src/core/assets.py` (typed loaders + canonical cross-OS SHA-256 hashing).
  - `src/core/context_builder.py` (structural isolation by signature, XML fencing + tag escaping, isolation proof generator).
  - `src/core/gate_a.py` (deterministic schema, word-limit, 1-sentence, `F#` grounding, Arendt/Mill/impersonation/hindsight validators + safe JSON parsers).
  - `tests/test_isolation.py` & `tests/test_gate_a.py`.

- [x] **Turn 3 — Database, Financial Ledger, Runtime Logging & OpenRouter Client** *(Commit `cbbe085`)*
  - `src/core/logging.py` (structured rotating runtime debug logger -> `logs/tribunal.log`, redacting API keys and tracebacks while preserving `caplog`).
  - `src/db/` (sync SQLAlchemy 2.0 `UTCDateTime` models for `cases`, `runs`, `agent_outputs`, `ledger_entries`, `human_judgments`; SQLite locally / Postgres via `DATABASE_URL` normalization and `Decimal` spend/budget guard).
  - `src/core/openrouter.py` (async `httpx` client with short-lived `session_factory` scopes never held across `await`, single fallback model chain, 1-to-1 deferred `usage.cost` ledger logging, 80%/100% budget cap enforcement, bounded violation-only Gate A retry without assistant echo).
  - Mocked unit tests passed (`38 passed` across 4 suites via in-memory SQLite + `MockTransport` + `tmp_path`); manual `src/scripts/smoke_openrouter.py` CLI ready pending `.env` key.
  - *Checkpoint safety line: repo is already Checkpoint-ready after Turn 3.*

- [x] **Turn 3.5 — Checkpoint Polish: Linter Gate, Pre-Orchestration Coordination Design & Spec/Governance Alignment** *(Commit `9c5946a`)*
  - Added `ruff>=0.14.0` linter (`[tool.ruff]`, `[tool.ruff.lint]`) to `pyproject.toml` and `src/scripts/pre_commit_check.py` + `tests/test_pre_commit.py`.
  - Authored `docs/LESSONS_LEARNED.md` (reusable engineering rules from Turns 1–3) and `docs/COORDINATION_DESIGN.md` (5-part multi-agent coordination design written before Turn 4).
  - Updated `SPEC.md` Section 1.5 (user model, fixed points, `Protocol` + `Budget` artifacts, 4 prompt-injection bounds, pitfalls) and `AGENTS.md` (branch-per-turn workflow, `ruff` + `pre_commit_check`, 5-heading Merge-Readiness Pack).
  - Backfilled Turn 3 SHA `cbbe085` in `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`.

- [x] **Turn 3.6 — Checkpoint Fix: `README.md` & `CLAUDE.md`** *(Commit `c0cd650`)*
  - Added concise, audience-scoped `README.md` (overview, Python 3.12 setup, offline verification table, current status, and navigation links to all 9 docs; zero hallucinated server commands).
  - Added minimal `CLAUDE.md` loading `@AGENTS.md` without duplicating rules.
  - Backfilled Turn 3.5 SHA `9c5946a` in `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`.

- [x] **Turn 4 — 2-Stage Orchestrator, FastAPI Backend & SSE Streaming** *(Commit `557b5c5`, merge `55fbda7`)*
  - `src/core/orchestrator.py` (parallel Stage 1 Advocates → strict Gate A barrier → parallel Stage 2 Judges; loud failure persistence; single-agent retry preserving `simulate_failure_role`; bounded `RunEventBus`; zero DB sessions across `await`).
  - `src/core/analytics.py` (pure `BudgetMetrics`, `Decimal`-summed costs, `LatencyDistribution` with `min`/`median`/`p95`/`max` and no `mean_ms`, excluding `BUDGET_BLOCKED`).
  - `"free"` preset in `config/models.json` (`ADR-006`, `reasoning_effort: "low"` for `z-ai/glm-5.3:free`, judge `max_tokens=8192`, `openrouter/free` fallback, actual returned `model` capture, optional `OPENROUTER_BASE_URL` override, `OpenRouterClient.aclose()`, and `on_status` callback).
  - `src/api/` (`GET /health`, `GET /` placeholder, `GET /api/cases/canonical`, `GET /api/models`, `POST/GET /api/runs` returning paired `protocol` + `budget` artifacts with pre-run `402` guard, `GET /api/runs/{id}/stream` SSE `RunEventBus`, `POST /api/runs/{id}/retry/{role_id}`, `POST /api/runs/{id}/human-judgment`, IP rate limiting with `TRUSTED_PROXY_HOPS`).
  - `tests/test_failure_modes.py` (12 offline mocked async tests covering happy path, Stage 1 barrier, `simulate_failure_role`, pre-run/mid-run budget caps, prompt/SQLi safety, SSE streaming, human judgment validation, and rate limiting; `57 passed, 2 warnings`).
  - Backfilled Turn 3.6 SHA `c0cd650` in `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`.
  - Critic hardening pass: fixed audit findings B1–B5 and I1–I10 (interrupted-run recovery, budget reservations, strict 1-to-1 ledger, input limits, SSE cleanup); `119 passed`, zero warnings.

- [x] **Turn 4.1 — Free Preset Fix & HTTP 429 Backoff** *(Commit `7a28941`, merge `bcf8f8d`)*
  - Moved all `"free"` roles to `z-ai/glm-5.3:free` at `low` reasoning effort after live testing (`ADR-006` amendment).
  - Added bounded 429 backoff on the primary model before fallback, with redacted reason logging; `136 passed`, zero warnings; live smoke passed.
  - Backfilled Turn 4 SHAs `557b5c5` / `55fbda7`.

- [x] **Turn 5 — Single-Origin Frontend UI** *(Commit `b58e19d`, merge `43c0126`)*
  - `src/static/index.html`, `styles.css`, `app.js`, and `favicon.svg`, served from `/static` with no build step and no external assets (`ADR-007`).
  - Case summary and editor, live 2-stage SSE tracker with the Gate A barrier, **Protocol** (3 equal unmerged judge columns, 2x2 advocate grid, Human Judgment) and **Budget** (per-agent usage, `min`/`median`/`p95`/`max`, per-call latency bars, raw ledger) views, retry buttons, isolation proofs, JSON downloads, and the run archive.
  - `tests/test_frontend_ui.py` (33 contract and security scans); `169 passed`, zero warnings. Browser-tested against an offline stub under a strict CSP.
  - Backfilled Turn 4.1 SHAs `7a28941` / `bcf8f8d`.

- [x] **Turn 6 — Gate B Semantic Auditor, `diverse_panel` & Benchmark Harness** *(Commit `dc39661`, merge `d679ce7`)*
  - `src/core/gate_b.py`: six isolated semantic checks per passed output, run after the judges, never blocking (`ADR-008`).
  - `diverse_panel` preset: seven vendors plus a separate auditor (stage 3 of the 1 → 2 → 7 model ladder).
  - 429 jitter now also applies to `Retry-After` waits.
  - `src/scripts/run_benchmarks.py`: `order-bias` and `presets` experiments with `--dry-run` and `--max-calls`. `218 passed`, zero warnings.
  - `docs/BENCHMARK.md`: the one live `free` run was partial (12 calls, 9 x HTTP 429, 1 verdict). Order bias and all paid presets were **not measured** until Turn 12.
  - Backfilled Turn 5 SHAs `b58e19d` / `43c0126`.
  - **Whole-Codebase Decay Audit (done before merge):** a read-only Critic pass returned `FIX_FIRST`. Its 7 fixes and 4 small cleanups are applied; the deferred items are listed under Turn 7.

- [x] **Turn 7 — Security Hardening, PostgreSQL Readiness & Render Blueprint** *(Pre-deploy code complete, commit `555bdfb`, merge `1323e4f`)*
  - Strict CSP and three other security headers on every response, `no-cache` on the UI files, and `DISABLE_OPENAPI_DOCS`.
  - `render.yaml`: one free web service and one free PostgreSQL database.
  - `tests/test_security_and_deploy.py` (32 tests); `250 passed`, zero warnings.
  - Backfilled Turn 6 SHAs `dc39661` / `d679ce7`.
  - **Turn 7b** *(Commit `affbf67`, merge `f2a6485`)*: `Dockerfile`, `.dockerignore`, and `railway.json` for Railway, with SnapDeploy as the fallback; `253 passed`.
  - **Deferred from the Turn 6 Decay Audit:**
    - [x] Default Gate B to off on `free` (UI only; the API default is unchanged). A fully throttled run made 56 mocked calls against a quota of 50 a day.
    - [x] Start with `--host 0.0.0.0 --port $PORT`, so Render can reach the server.
    - [x] Reject NUL (`\u0000`) in `ChargeSheet` text. SQLite accepts it, but PostgreSQL refuses it.
    - [x] Make startup recovery skip recently updated runs, so an overlapping deploy cannot fail a live run.
    - [x] Set a database `connect_timeout`, and compute spend with SQL `SUM` instead of loading every ledger row.
    - [ ] Measure the real proxy hop count on the live host. `render.yaml` assumes `TRUSTED_PROXY_HOPS=1`; if that is too low, visitors share one rate limit. *Open: it needs access to the Railway service, and nothing public shows it.*
    - [x] Send a strict CSP, disable `/docs` (it loads a CDN), and set `Cache-Control` on `/static`.
    - [ ] Record the reservation cost, not `$0`, for a paid call that times out. *Deferred: it changes ledger accounting. Four such calls in Turn 12 were recorded at $0.*
    - [ ] Use per-model fallback prices when a paid model omits `usage.cost`. *Deferred: every answered paid call in Turn 12 returned a cost, so the fallback was not needed.*
    - [x] Verify the Protocol and Budget JSON downloads as real files in a browser.
  - [x] Deployed to Railway with Neon PostgreSQL.
  - **Live site checks:**
    - [x] A complete run through all 3 judges. Run `071ca803-6e8f-413d-8182-1203b147c360` finished on 22 Dec at 22:11 IST: `free` preset, Gate B off, 7 of 7 agents passed, 48 ledger rows, $0.
    - [x] Persistence of a Human Judgment. The one saved on that run at 22:12 IST was still returned by the live API on 23 Dec, after the Turn 9 deploy.
    - [x] A custom charge sheet. Run `a4b97234-252a-4fb6-a40f-1d1111f179a8` on 23 Dec: case `TRB-BC-001`, `economy`, Gate B off, `COMPLETED`, 7 of 7 agents passed, $0.0099.
    - [x] A simulated Judge B failure and recovery. Run `959cc52c-16bb-4672-8538-e470a1638c06` on 23 Dec: first `PARTIAL_FAILURE` with `SIMULATED_FAILURE` on Judge B and both other rulings kept, then `COMPLETED` after one **Retry Agent**, $0.0107.
    - [x] A paid run with Gate B on. Run `ac002dfe-ee0a-445d-b678-b04c74c63bee` on 23 Dec: `economy`, `COMPLETED`, $0.0276. Two audits were first refused with `HTTP_402` for low credit and passed through **Retry Audit**. Final audits: 1 clean, 6 flagged, 0 failed.

- [x] **Turn 8 — Live Free-Preset Fix, Final `README.md` & Audit Close-Out** *(Commit `0008f9e`, merge `96d7e5a`)*
  - `free` preset: `openrouter/free` first, `z-ai/glm-5.3:free` as the fallback, with per-preset timeouts of 75s / 75s / 60s (`ADR-006` addendum). The first live run had 27 of 27 GLM calls refused.
  - `README.md`: live URL, live stack, and a quick verification guide. `257 passed`, zero warnings.
  - Backfilled Turn 7b SHAs `affbf67` / `f2a6485`.
  - **Follow-up** *(Branch `fix/empty-reply-retry`)*: an empty HTTP 200 reply is retried once on the primary model; `261 passed`.
  - **Close-out checks:**
    - [x] A live run with the new settings (see the live site checks under Turn 7).
    - [x] Fresh-clone setup check, run on 23 Dec at `fcae1e4` in a new folder with a new Python 3.12.9 environment: `pip install -e ".[dev]"` succeeded, all 261 tests passed with zero warnings, and `validate_assets` passed 9 of 9. The clone was then deleted.
    - [x] A final Git tag. `v1.0.0` points to the Turn 12 merge commit `f59f72b`.

- [x] **Turn 9 — Nemotron Presets on NVIDIA NIM & Paid-Preset Gate** *(Commit `136aa8b`, merge `eeb4289`; **reverted in Turn 10**)*
  - Three $0 NVIDIA NIM presets and an `ALLOW_PAID_PRESETS` switch. Neither is in the current code, and the open tasks for them are dropped (`ADR-009`).

- [x] **Turn 10 — Revert Turn 9 & Submission Close-Out** *(Commit `7cb618d`, merge `e448992`, revert `fcae1e4`)*
  - Code is back to the Turn 8 state (`9d04239`), with OpenRouter as the only provider. `261 passed`, zero warnings.
  - Synced the docs with the live run, and backfilled the Turn 8 follow-up and Turn 9 SHAs.
  - Ran the fresh-clone setup check left open in Turn 8.

- [x] **Turn 11 — Gate B Token Budget, Status Pill & Restricted Audit Retry** *(Commit `1329a21`, merge `035bccb`)*
  - Gate B gets `max_tokens: 6144` and 60s on every preset, one reasoning control per request, and `finish_reason` in its errors (`ADR-010`).
  - Run-header Gate B status, a Past Runs badge, and **Retry Audit** for audits that failed to execute. `294 passed`, zero warnings.
  - [x] Confirm the new budget with a live Gate B run on a paid preset. Done with real model calls on `economy`: all 7 audits finished in local run `b1fc2e38-0dc8-4115-ac54-2fe42a850e9d` (3 clean, 4 flagged) and in saved export `6db43b9f-ce1b-4ae0-b274-0f7871d7300c` (1 clean, 6 flagged). Neither is on the live site; live run `ac002dfe-ee0a-445d-b678-b04c74c63bee` followed.
  - [x] Add the Retry Audit control and the header status to `DESIGN_SPEC.md` (approved by the owner after the merge).

- [x] **Turn 12 — Paid Benchmarks & v1.0.0 Audit** *(Commit `833ccef`, merge `f59f72b`)*
  - `docs/BENCHMARK.md`: paid preset comparison with Gate B on, and order bias on `economy` and `frontier_judges`. $0.3021 in the ledger, 72 calls, no cap reached.
  - Checked the live app and four saved exports. The live database then held only run `071ca803-6e8f-413d-8182-1203b147c360`; the four exported runs return 404 there.
  - **Follow-up** *(Commit `6913f21`, tag `v1.0.1`)*: ran the three missing live checks listed under Turn 7. Docs only.
  - Full documentation audit, and version `1.0.0` in `pyproject.toml` and the API. `294 passed`, zero warnings.
  - **Open:**
    - [x] A `diverse_panel` run that reaches the judges. *Done in Turn 13 with a new lineup (`ADR-011`).*
    - [ ] A `frontier_judges` run with all three rulings. *Judge A timed out on both models.*
    - [x] Raise the advocate token limit on DeepSeek. *Done in Turn 13 for `economy`; `frontier_judges` keeps 4,096.* *Four advocate replies in Turn 12 ran out at 4,096 tokens; all recovered on retry.*

- [x] **Turn 13 — Two Versions: One LLM vs. Seven LLMs** *(Commit `2ea4ae4`, merge `6c84cfc`, tag `v1.1.0`)*
  - Version 1 is `economy` and Version 2 is `diverse_panel`, labelled in the picker, the run header, and Past Runs. Only the models differ, and `validate_assets` enforces it.
  - New Version 2 lineup with 14 non-colliding models (`ADR-011`). Both measured runs completed with 7 of 7 participants passing on the first try. `299 passed`, zero warnings.
  - `docs/BENCHMARK.md`: Version 1 vs. Version 2 comparison and order bias on both.
  - **Live site checks (24 Dec):**
    - [x] A clean Version 2 run with Gate B on. Run `733a623b-92f7-41c6-a97d-abd6a6685f6b`: `COMPLETED`, 7 of 7 participants on 7 different LLMs, no HTTP 402, $0.0428. Audits: 2 clean, 5 flagged, 0 failed.
    - [x] Recovery of the first live run `59fdbd00-6a8b-488e-b8be-b441984950be`. Low credit had refused Daenerys and Judges A and B. Now `COMPLETED`, $0.0478.
    - [x] Recovery of the second live run `21b5125b-cf80-4057-a09b-ae525c8cbd5f`. Low credit had refused Daenerys. Now `COMPLETED`, $0.0430.
