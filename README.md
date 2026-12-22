# The Tribunal

**Audience:** Course reviewers and engineers inspecting, auditing, or running this repository.

**Live app:** <https://the-tribunal-production-31686f5b.up.railway.app/>
(It sleeps when idle, so the first visit may take a few extra seconds.)

## Overview

**The Tribunal** is a cognified multi-agent moral and political inquiry engine built around canonical Case `TRB-JS-001` (Jon Snow). Four structurally isolated Advocates (`jon_snow`, `tyrion_lannister`, `daenerys_targaryen`, `grey_worm`) argue the Charge Sheet in parallel; their briefs pass a strict **Gate A** deterministic validation barrier before three structurally isolated Judges (`judge_a_kant`, `judge_b_mill`, `judge_c_arendt`) issue independent, unmerged rulings side by side. The system never averages, votes on, or summarizes verdicts—final judgment stays with the human user—and every outbound model call maps 1-to-1 to an append-only SQLAlchemy financial ledger row.

## Quick Verification Guide

1. **Open the app.** Use the live URL above, or run it locally:

   ```
   pip install -e ".[dev]"
   uvicorn src.api.app:app --reload
   ```

   Then open `http://127.0.0.1:8000`. Local runs need `OPENROUTER_API_KEY` or `NVIDIA_API_KEY` in `.env` (see [installation](#prerequisites--installation)).
2. **Convene `TRB-JS-001`.** The case is preloaded, so press **Convene Tribunal**. Four Advocates run first, and the Judges start only when all four pass Gate A. To see a failure on purpose, pick an agent under **Failure-mode test**, then press **Retry Agent** on its failed card.
3. **Inspect the results.**
   - **Artifact 1: Protocol** shows three independent rulings (Kant, Mill, Arendt) side by side, never merged. Open **Isolation Proof** on any card to see what that agent did and did not receive.
   - **Artifact 2: Budget & Latency** shows cost and tokens per agent, `Min` / `Median` / `P95` / `Max` latency, and every ledger row.
   - Both views download as JSON.
4. **Record Your Final Judgment** once the Judges have finished, then reload the page. The run and your judgment come back from the database (PostgreSQL on the live app, SQLite locally).

> **Free models are unreliable.** A real agent failure shows its exact error, and **Retry Agent** reruns only that agent. OpenRouter allows about 50 free requests a day without credits, shared by everyone using the live app.

## Live Stack

| Part | Service |
| --- | --- |
| Web app | Railway, built from the [`Dockerfile`](Dockerfile), one worker, Serverless scale-to-zero |
| Database | Neon PostgreSQL through `DATABASE_URL`, so runs survive restarts and deploys |
| Models | OpenRouter. The default `free` preset uses `openrouter/free`, then `z-ai/glm-5.3:free` as the fallback. Three optional presets use NVIDIA NIM ([below](#model-presets)) |
| Gate B audit | Off by default on the free presets to save requests. One click on its checkbox turns it on |

## Prerequisites & Installation

- **Python:** 3.12 (`.venv` recommended; verify the active interpreter launches cleanly before creating `.venv`).
- **API Key (optional for offline verification):** Live runs and the smoke script need an OpenRouter key, or an NVIDIA key for the `nemotron_*` presets.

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

> **Note:** `--retries 1 --timeout 3` prevents stalls if a local pip `extra-index-url` mirror is unreachable (if needed, prefix with `PIP_CONFIG_FILE=NUL` on Unix or `$env:PIP_CONFIG_FILE="NUL"` in PowerShell).

Edit `.env` only when running live calls:
- `OPENROUTER_API_KEY=` — required solely for live OpenRouter calls (never committed; `.env` is gitignored).
- `NVIDIA_API_KEY=` — required solely for the `nemotron_*` presets. `NVIDIA_BASE_URL` optionally overrides `https://integrate.api.nvidia.com/v1`.
- `ALLOW_PAID_PRESETS=true` — set `false` to disable every paid preset, for new runs and retries.
- `DATABASE_URL=sqlite:///./data/tribunal.db` — default local SQLite store (`postgres://` / `postgresql://` URLs are normalized to `postgresql+psycopg://` for hosted PostgreSQL such as Neon).

## Model Presets

| Preset | Provider | Models | Cost |
| --- | --- | --- | --- |
| `free` (default) | OpenRouter | `openrouter/free`, then `z-ai/glm-5.3:free` | $0 |
| `nemotron_bolt` | NVIDIA NIM | Nemotron 3.5 Bolt E4B, then Lightning | $0 |
| `nemotron_lightning` | NVIDIA NIM | Nemotron 3.5 Lightning 30B, then Super VL | $0 |
| `nemotron_super` | NVIDIA NIM | Nemotron 3.5 Super VL 120B, then Lightning | $0 |
| `economy`, `frontier_judges`, `diverse_panel` | OpenRouter | See [`config/models.json`](config/models.json) | Paid |

A preset is greyed out, with the reason, when its API key is missing or `ALLOW_PAID_PRESETS=false`. The Nemotron presets have not been run live yet; [`ADR-009`](docs/DECISIONS.md) lists what to check first.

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

Without an API key the page still loads, but every preset is disabled and says which key is missing. The **Failure-mode test** dropdown forces one agent to fail so you can check its error card and retry.

## Verify

All automated checks run offline with zero live API calls.

| Check | Windows PowerShell | macOS / Linux |
| --- | --- | --- |
| Validate canonical case & role assets | `.venv\Scripts\python.exe -m src.scripts.validate_assets` | `.venv/bin/python -m src.scripts.validate_assets` |
| Run offline test suite (300 tests) | `.venv\Scripts\python.exe -m pytest -v` | `.venv/bin/python -m pytest -v` |
| Run type checker (`mypy --strict`) | `.venv\Scripts\python.exe -m mypy --strict src` | `.venv/bin/python -m mypy --strict src` |
| Run linter (`ruff`) | `.venv\Scripts\python.exe -m ruff check src tests` | `.venv/bin/python -m ruff check src tests` |
| Run staged secret & hygiene gate | `.venv\Scripts\python.exe -m src.scripts.pre_commit_check` | `.venv/bin/python -m src.scripts.pre_commit_check` |
| Manual 1-advocate smoke check *(requires `.env` key)* | `.venv\Scripts\python.exe -m src.scripts.smoke_openrouter` | `.venv/bin/python -m src.scripts.smoke_openrouter` |
| Benchmark harness dry run *(mocked, no key)* | `.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --dry-run` | `.venv/bin/python -m src.scripts.run_benchmarks order-bias --dry-run` |

> Run `pre_commit_check` **after** `git add` so it scans staged Git index blobs for `.env` files (excluding `.env.example`) and `sk-or-v1-...` or `nvapi-...` key patterns in non-test text files, then executes `ruff`, `mypy --strict src`, and `validate_assets`.

## Current Build Status

- **Turns 1–9 are complete.** They cover the specifications and versioned role assets, isolated context builders, Gate A validators, the append-only ledger and budget guard (`$0.15/run`, `$1.00/day`, `$4.00` lifetime), the 2-stage orchestrator with FastAPI and SSE, the web UI, the optional Gate B audit, the seven-vendor `diverse_panel` preset, the benchmark harness, security headers, the Railway deployment, and the three Nemotron presets with the paid-preset gate.
- **Live evidence so far:** the first live run stopped at Stage 1. Three Advocates passed and one failed after several retries. Turn 8 changed the `free` preset in response ([`ADR-006`](docs/DECISIONS.md)). No full live run has been recorded with the new settings yet.
- **Not measured:** order bias, the paid presets, the Nemotron presets, and Gate B on live models ([`docs/BENCHMARK.md`](docs/BENCHMARK.md)). With Gate B on, a run needs at least 14 model calls instead of 7.

## Project Navigation

| Document | Purpose |
| --- | --- |
| [`SPEC.md`](SPEC.md) | Product contract, schemas, Gate A/B rules, budget caps, security bounds, and API spec |
| [`DESIGN_SPEC.md`](DESIGN_SPEC.md) | UI flow, information hierarchy, unmerged 3-column verdict layout, and failure states |
| [`AGENTS.md`](AGENTS.md) | Repository invariants, working protocol, and mandatory verification gate |
| [`docs/COORDINATION_DESIGN.md`](docs/COORDINATION_DESIGN.md) | 5-part pre-orchestration multi-agent workflow, isolation boundaries, and failure policy |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Architecture Decision Records (ADR-001 through ADR-009) |
| [`docs/LESSONS_LEARNED.md`](docs/LESSONS_LEARNED.md) | Reusable engineering rules distilled from Turns 1–9 |
| [`docs/BENCHMARK.md`](docs/BENCHMARK.md) | Benchmark results, what is not measured, and the commands to measure it |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Turn-by-turn plan synced with Checkpoint and Final deadlines |
| [`docs/AUDIT_TRAIL.md`](docs/AUDIT_TRAIL.md) | Master turn index linking specs, decisions, verification outputs, history, and commit SHAs |
| [`CHANGELOG.md`](CHANGELOG.md) | Chronological release and turn-level change log (IST timestamps) |
