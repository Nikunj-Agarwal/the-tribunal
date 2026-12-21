# The Tribunal

**Audience:** Course reviewers and engineers inspecting, auditing, or running this repository.

## Overview

**The Tribunal** is a cognified multi-agent moral and political inquiry engine built around canonical Case `TRB-JS-001` (Jon Snow). Four structurally isolated Advocates (`jon_snow`, `tyrion_lannister`, `daenerys_targaryen`, `grey_worm`) argue the Charge Sheet in parallel; their briefs pass a strict **Gate A** deterministic validation barrier before three structurally isolated Judges (`judge_a_kant`, `judge_b_mill`, `judge_c_arendt`) issue independent, unmerged rulings side by side. The system never averages, votes on, or summarizes verdicts—final judgment stays with the human user—and every outbound OpenRouter call maps 1-to-1 to an append-only SQLAlchemy financial ledger row.

## Prerequisites & Installation

- **Python:** 3.12 (`.venv` recommended; verify the active interpreter launches cleanly before creating `.venv`).
- **API Key (optional for offline verification):** An OpenRouter API key is only needed for the manual live smoke script.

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
- `DATABASE_URL=sqlite:///./data/tribunal.db` — default local SQLite store (`postgres://` / `postgresql://` URLs are normalized to `postgresql+psycopg://` for Render PostgreSQL).

## How to Run & Verify (Current State — Turns 1–3.5 Complete)

All automated checks run offline with zero live API calls.

| Check | Windows PowerShell | macOS / Linux |
| --- | --- | --- |
| Validate canonical case & role assets | `.venv\Scripts\python.exe -m src.scripts.validate_assets` | `.venv/bin/python -m src.scripts.validate_assets` |
| Run offline test suite (41 tests) | `.venv\Scripts\python.exe -m pytest -v` | `.venv/bin/python -m pytest -v` |
| Run type checker (`mypy --strict`) | `.venv\Scripts\python.exe -m mypy --strict src` | `.venv/bin/python -m mypy --strict src` |
| Run linter (`ruff`) | `.venv\Scripts\python.exe -m ruff check src tests` | `.venv/bin/python -m ruff check src tests` |
| Run staged secret & hygiene gate | `.venv\Scripts\python.exe -m src.scripts.pre_commit_check` | `.venv/bin/python -m src.scripts.pre_commit_check` |
| Manual 1-call OpenRouter smoke check *(requires `.env` key)* | `.venv\Scripts\python.exe -m src.scripts.smoke_openrouter` | `.venv/bin/python -m src.scripts.smoke_openrouter` |

> Run `pre_commit_check` **after** `git add` so it scans staged Git index blobs for `.env` files (excluding `.env.example`) and `sk-or-v1-...` key patterns in non-test text files, then executes `ruff`, `mypy --strict src`, and `validate_assets`.

## Current Build Status

- **Complete (Turns 1–3.5):** Specifications, canonical `TRB-JS-001` case and 7 versioned role assets, signature-enforced isolated context builders, deterministic Gate A validators, SQLAlchemy 2.0 append-only ledger & budget guard (`$0.15/run`, `$1.00/day`, `$4.00` lifetime), async OpenRouter client with secret-redacting logging, `ruff` + pre-commit secret gate, and 41 offline tests.
- **Upcoming:** Turn 4 adds the 2-stage FastAPI + SSE orchestrator (`turn-4-orchestrator-api`), Turn 5 builds the single-origin web UI, Turn 6 runs Gate B auditing, model benchmarks, and a whole-codebase decay audit, and Turn 7 deploys to Render.
- **Status Note:** No web server or UI entrypoint exists yet—full milestones and sequence live in [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Project Navigation

| Document | Purpose |
| --- | --- |
| [`SPEC.md`](SPEC.md) | Product contract, schemas, Gate A/B rules, budget caps, security bounds, and API spec |
| [`DESIGN_SPEC.md`](DESIGN_SPEC.md) | UI flow, information hierarchy, unmerged 3-column verdict layout, and failure states |
| [`AGENTS.md`](AGENTS.md) | Repository invariants, working protocol, and mandatory verification gate |
| [`docs/COORDINATION_DESIGN.md`](docs/COORDINATION_DESIGN.md) | 5-part pre-orchestration multi-agent workflow, isolation boundaries, and failure policy |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Architecture Decision Records (ADR-001 through ADR-005) |
| [`docs/LESSONS_LEARNED.md`](docs/LESSONS_LEARNED.md) | Reusable engineering rules distilled from Turns 1–3 |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Turn-by-turn plan synced with Checkpoint and Final deadlines |
| [`docs/AUDIT_TRAIL.md`](docs/AUDIT_TRAIL.md) | Master turn index linking specs, decisions, verification outputs, history, and commit SHAs |
| [`CHANGELOG.md`](CHANGELOG.md) | Chronological release and turn-level change log (IST timestamps) |
