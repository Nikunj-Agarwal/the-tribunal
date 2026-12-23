# The Tribunal

**Audience:** Course reviewers and engineers inspecting, auditing, or running this repository.

**Live app:** <https://the-tribunal-production-31686f5b.up.railway.app/>
(It sleeps when idle, so the first visit may take a few extra seconds.)

## Two Versions, One App

The asset pack asks for the Tribunal in two versions. Both are in this repository and in the live app. Pick one under **Model preset**.

| | Version 1 | Version 2 |
| --- | --- | --- |
| Who plays the 7 participants | **The same LLM** for all 4 Advocates and 3 Judges | **7 different LLMs**, one per participant |
| Preset | `economy` | `diverse_panel` |
| Models | DeepSeek V4.1 Flash | Mistral, Qwen, GLM, Grok (Advocates); GPT, Gemini, Claude (Judges) |
| Run header shows | `Version 1 · 1 LLM` | `Version 2 · 7 LLMs` |
| Measured cost with Gate B | $0.0115 | $0.0377 and $0.0414 |

Everything else is identical: charge sheet, role profiles, sequence, output formats, isolation, limits, Gate A, Gate B auditor, UI, and ledger. Fallback models follow the same rule, and [`validate_assets`](src/scripts/validate_assets.py) enforces all of it. See the [measured comparison](docs/BENCHMARK.md#version-1-vs-version-2-live-paid).

The default `free` preset is neither version: OpenRouter's free router picks a model per call, so several LLMs may answer. `frontier_judges` is an extra preset.

## Overview

**The Tribunal** is a cognified multi-agent moral and political inquiry engine built around canonical Case `TRB-JS-001` (Jon Snow). Four structurally isolated Advocates (`jon_snow`, `tyrion_lannister`, `daenerys_targaryen`, `grey_worm`) argue the Charge Sheet in parallel; their briefs pass a strict **Gate A** deterministic validation barrier before three structurally isolated Judges (`judge_a_kant`, `judge_b_mill`, `judge_c_arendt`) issue independent, unmerged rulings side by side. The system never averages, votes on, or summarizes verdicts—final judgment stays with the human user—and every outbound OpenRouter call maps 1-to-1 to an append-only SQLAlchemy financial ledger row.

## Quick Verification Guide

1. **Open the app.** Use the live URL above, or run it locally:

   ```
   pip install -e ".[dev]"
   uvicorn src.api.app:app --reload
   ```

   Then open `http://127.0.0.1:8000`. Local runs need `OPENROUTER_API_KEY` in `.env` (see [installation](#prerequisites--installation)).
2. **Convene `TRB-JS-001`.** The case is preloaded. Choose **Version 1** or **Version 2** under **Model preset** (or keep the free default), then press **Convene Tribunal**. Four Advocates run first, and the Judges start only when all four pass Gate A. To see a failure on purpose, pick an agent under **Failure-mode test**, then press **Retry Agent** on its failed card.
3. **Inspect the results.**
   - **Artifact 1: Protocol** shows three independent rulings (Kant, Mill, Arendt) side by side, never merged. Open **Isolation Proof** on any card to see what that agent did and did not receive.
   - **Artifact 2: Budget & Latency** shows cost and tokens per agent, `Min` / `Median` / `P95` / `Max` latency, and every ledger row.
   - Both views download as JSON.
4. **Record Your Final Judgment** once the Judges have finished, then reload the page. The run and your judgment come back from the database (PostgreSQL on the live app, SQLite locally).

> **Free models are unreliable.** A real agent failure shows its exact error, and **Retry Agent** reruns only that agent. **Retry Audit** does the same for a Gate B audit that failed to run; a finished audit cannot be repeated. OpenRouter allows about 50 free requests a day without credits, shared by everyone using the live app.

## Live Stack

| Part | Service |
| --- | --- |
| Web app | Railway, built from the [`Dockerfile`](Dockerfile), one worker, Serverless scale-to-zero |
| Database | Neon PostgreSQL through `DATABASE_URL`, so runs survive restarts and deploys |
| Models | OpenRouter. The default `free` preset uses `openrouter/free`, then `z-ai/glm-5.3:free` as the fallback |
| Gate B audit | Off by default on `free` to save requests. One click on its checkbox turns it on. The run header shows its progress and results |

## Prerequisites & Installation

- **Python:** 3.12 (`.venv` recommended; verify the active interpreter launches cleanly before creating `.venv`).
- **API Key (optional for offline verification):** An OpenRouter API key is needed only to run the Tribunal live or to use the smoke script.

```powershell
# Windows (PowerShell)
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]" --retries 1 --timeout 3
Copy-Item .env.example .env
```

```bash
# macOS / Linux
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]" --retries 1 --timeout 3
cp .env.example .env
```

> **Note:** `--retries 1 --timeout 3` prevents stalls if a local pip `extra-index-url` mirror is unreachable (if needed, first run `export PIP_CONFIG_FILE=/dev/null` on macOS / Linux or `$env:PIP_CONFIG_FILE="nul"` in PowerShell; `nul` must be lowercase).

Edit `.env` only when running live calls:
- `OPENROUTER_API_KEY=` — required solely for live OpenRouter calls (never committed; `.env` is gitignored).
- `DATABASE_URL=sqlite:///./data/tribunal.db` — default local SQLite store (`postgres://` / `postgresql://` URLs are normalized to `postgresql+psycopg://` for hosted PostgreSQL such as Neon).

## Run the Web App

```powershell
# Windows (PowerShell)
.venv\Scripts\python.exe -m uvicorn src.api.app:app --workers 1 --timeout-graceful-shutdown 10
```

```bash
# macOS / Linux
.venv/bin/python -m uvicorn src.api.app:app --workers 1 --timeout-graceful-shutdown 10
```

Open `http://127.0.0.1:8000`. Case `TRB-JS-001` is preloaded and the default `free` preset costs nothing. Use exactly one worker, because active runs are held in memory.

Without an API key the page still loads, but every advocate fails with a message that `OPENROUTER_API_KEY` is missing. The **Failure-mode test** dropdown forces one agent to fail so you can check its error card and retry.

## Verify

All automated checks run offline with zero live API calls.

| Check | Windows PowerShell | macOS / Linux |
| --- | --- | --- |
| Validate canonical case & role assets | `.venv\Scripts\python.exe -m src.scripts.validate_assets` | `.venv/bin/python -m src.scripts.validate_assets` |
| Run offline test suite (299 tests) | `.venv\Scripts\python.exe -m pytest -v` | `.venv/bin/python -m pytest -v` |
| Run type checker (`mypy --strict`) | `.venv\Scripts\python.exe -m mypy --strict src` | `.venv/bin/python -m mypy --strict src` |
| Run linter (`ruff`) | `.venv\Scripts\python.exe -m ruff check src tests` | `.venv/bin/python -m ruff check src tests` |
| Run staged secret & hygiene gate | `.venv\Scripts\python.exe -m src.scripts.pre_commit_check` | `.venv/bin/python -m src.scripts.pre_commit_check` |
| Manual 1-call OpenRouter smoke check *(requires `.env` key)* | `.venv\Scripts\python.exe -m src.scripts.smoke_openrouter` | `.venv/bin/python -m src.scripts.smoke_openrouter` |
| Benchmark harness dry run *(mocked, no key)* | `.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --dry-run` | `.venv/bin/python -m src.scripts.run_benchmarks order-bias --dry-run` |

> Run `pre_commit_check` **after** `git add` so it scans staged Git index blobs for `.env` files (excluding `.env.example`) and `sk-or-v1-...` key patterns in non-test text files, then executes `ruff`, `mypy --strict src`, and `validate_assets`.

## Current Build Status

- **Turns 1–13 are complete.** They cover the specifications and versioned role assets, isolated context builders, Gate A validators, the append-only ledger and budget guard (`$0.15/run`, `$1.00/day`, `$4.00` lifetime), the 2-stage orchestrator with FastAPI and SSE, the web UI, the optional Gate B audit, the seven-vendor `diverse_panel` preset, the benchmark harness, security headers, and the Railway deployment. Turn 9 was reverted in Turn 10 ([`ADR-009`](docs/DECISIONS.md)). Turn 11 gave Gate B a larger token budget and a restricted **Retry Audit** ([`ADR-010`](docs/DECISIONS.md)). Turn 12 ran the paid benchmarks and audited the docs. Turn 13 made the two versions explicit and replaced the unreliable Version 2 models ([`ADR-011`](docs/DECISIONS.md)).
- **Live app, free preset:** one full run, `071ca803-6e8f-413d-8182-1203b147c360`, with the `free` preset and Gate B off. It first stopped at Stage 1, because one Advocate kept failing. After Turn 8 changed the preset ([`ADR-006`](docs/DECISIONS.md)), a retry passed and all three Judges ruled. It took 48 model calls, of which 7 produced the accepted answers, at $0. The run and its Human Judgment are stored in Neon.
- **Live app, `economy` preset (23 December):** three more runs completed and are stored in Neon: `ac002dfe-ee0a-445d-b678-b04c74c63bee` with Gate B on ($0.0276; 1 output clean, 6 flagged), `a4b97234-252a-4fb6-a40f-1d1111f179a8` with a custom case ($0.0099), and `959cc52c-16bb-4672-8538-e470a1638c06` with a simulated Judge B failure and recovery ($0.0107). Two Gate B audits first failed with `HTTP_402`, because the key was low on credit, and passed on **Retry Audit**.
- **Live app, Version 2 (24 December):** run `733a623b-92f7-41c6-a97d-abd6a6685f6b` completed with Gate B on: 7 of 7 participants passed on the first try, on 7 different LLMs, for $0.0428. Two earlier Version 2 runs first stopped because the key was low on credit, and were completed with **Retry Agent**: `59fdbd00-6a8b-488e-b8be-b441984950be` and `21b5125b-cf80-4057-a09b-ae525c8cbd5f`.
- **Paid benchmarks (23 December, run locally, [`docs/BENCHMARK.md`](docs/BENCHMARK.md)):** Version 1 completed its run and Version 2 completed both of its runs, all with 7 of 7 participants passing Gate A on the first try. Each Judge gave the same ruling in both versions, and no verdict changed when the briefs were reversed (6 pairs per version). One of the 21 Gate B audits failed to run. `frontier_judges` cost $0.0760 in Turn 12 and lost one Judge to timeouts.
- **Still open:** `frontier_judges` has no run with all three rulings. With Gate B on, a run needs at least 14 model calls instead of 7. See [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Project Navigation

| Document | Purpose |
| --- | --- |
| [`SPEC.md`](SPEC.md) | Product contract, schemas, Gate A/B rules, budget caps, security bounds, and API spec |
| [`DESIGN_SPEC.md`](DESIGN_SPEC.md) | UI flow, information hierarchy, unmerged 3-column verdict layout, and failure states |
| [`AGENTS.md`](AGENTS.md) | Repository invariants, working protocol, and mandatory verification gate |
| [`docs/COORDINATION_DESIGN.md`](docs/COORDINATION_DESIGN.md) | 5-part pre-orchestration multi-agent workflow, isolation boundaries, and failure policy |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Architecture Decision Records (ADR-001 through ADR-011) |
| [`docs/LESSONS_LEARNED.md`](docs/LESSONS_LEARNED.md) | Reusable engineering rules distilled from Turns 1–13 |
| [`docs/BENCHMARK.md`](docs/BENCHMARK.md) | Measured cost, latency, Gate A/B results, and order bias, with the limits of each |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Turn-by-turn plan synced with Checkpoint and Final deadlines |
| [`docs/AUDIT_TRAIL.md`](docs/AUDIT_TRAIL.md) | Master turn index linking specs, decisions, verification outputs, history, and commit SHAs |
| [`CHANGELOG.md`](CHANGELOG.md) | Chronological release and turn-level change log (IST timestamps) |
