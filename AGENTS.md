# AGENTS.md — The Tribunal

## 1. Mission & Non-Negotiable Invariants
This repository implements **The Tribunal**, a cognified web application where 4 isolated Advocates argue a Charge Sheet and 3 isolated Judges issue independent moral/political rulings.

1. **Structural Isolation (Hard Invariant):** No Advocate may ever receive another Advocate's output. No Judge may ever receive another Judge's ruling. Enforce this by function signature in `src/core/context_builder.py`—never rely on prompt instructions alone.
2. **No Verdict Synthesis:** Never merge, average, majority-vote, or summarize the 3 judge verdicts. Final judgment stays strictly with the human user.
3. **Loud Failure Only:** If any LLM call fails, times out, violates budget caps, or fails validation after retries, persist and display `status: "FAILED"` with the exact error reason. Never render blanks, defaults, or guesses as a verdict.
4. **Role/Model Separation:** Role instructions, rules, and versions live exclusively in `assets/roles/`. OpenRouter model IDs, fallbacks, and budget ceilings live in `config/models.json`. Never hardcode model slugs in Python code.
5. **Financial Ledger:** Every outbound OpenRouter request (succeeded, retried, or failed) must write a row to `ledger_entries` recording `run_id`, `role_id`, `role_version`, `model_id`, `tokens_in`, `tokens_out`, `cost_usd`, `latency_ms`, and `status`.
6. **Single-Client Routing, One Home & Append-Only Ledger:** Route every LLM call exclusively through `src/core/openrouter.py`, keep one authoritative store for each fact (search existing tables before adding any new one), and treat `ledger_entries` as strictly append-only (no update or delete helpers).

## 2. Tech Stack & Conventions
- **Backend:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0 (SQLite locally, Neon PostgreSQL in production, both via `DATABASE_URL`), `httpx` (async) for OpenRouter API calls.
- **Two versions:** The asset pack requires Version 1 (`economy`, one LLM for all 7 participants) and Version 2 (`diverse_panel`, 7 different LLMs, fallbacks included). Only the models may differ between them; `validate_assets` enforces this (SPEC Section 1.6).
- **Hosting:** Railway, built from the `Dockerfile`. The Render Blueprint (`render.yaml`) is also supported.
- **Frontend:** Single-origin static UI served by FastAPI (`src/static/index.html`, `src/static/styles.css`, `src/static/app.js`), fully self-hosted with no CDN or other external assets (ADR-007). No Node build step required.
- **Secrets:** `OPENROUTER_API_KEY` lives strictly in server-side `.env` (gitignored). Never expose keys to client JS or logs.
- **Type Safety:** Full type annotations everywhere. `mypy --strict src` must pass with 0 errors.

## 3. Working Protocol (Golden Triad)
- **Plan First:** Before modifying or creating code files, present a concise numbered plan listing exact files, invariants affected, and tests you will run. Wait for human approval.
- **No Silent Guesses:** If `SPEC.md` or `DESIGN_SPEC.md` is ambiguous, STOP and ask 1–3 concrete questions. Never pick silently.
- **Act as Critic:** If an instruction risks breaking an invariant, causing silent failure, or leaking secrets, object explicitly before coding.
- **Scope Guardrails:** Never alter `SPEC.md`, `DESIGN_SPEC.md`, or `assets/roles/` without explicit approval. Never delete or weaken existing tests to make a run pass.
- **Lessons Learned:** Read `docs/LESSONS_LEARNED.md` before planning any turn and record new reusable rules when bugs or corrections arise.
- **Branch-Per-Turn Workflow:** Starting Turn 4, work on one dedicated Git branch per turn (e.g., `turn-4-orchestrator-api`) and merge to `main` only after passing the 5-heading Merge-Readiness Pack.

## 4. Mandatory Verification Gate & Audit Trail (Every Build Turn)
Before reporting a turn complete:
1. Run and paste exact outputs for:
   1. `ruff check src tests`
   2. `mypy --strict src`
   3. `pytest -v`
   4. `python -m src.scripts.validate_assets`
   5. `node --check src/static/app.js`
   6. `python -m src.scripts.pre_commit_check` (after `git add`)
2. Update the engineering audit record:
   - Append the turn entry to `CHANGELOG.md` (with IST timestamp).
   - Add the turn row to `docs/AUDIT_TRAIL.md`.
   - Check off completed turns in `docs/ROADMAP.md`.
   - Create a new timestamped turn history file `docs/history/YYYY-MM-DD_HHMM_turn-XX_<short-slug>.md` (IST timestamp) structured with the **5-Heading Merge-Readiness Pack**: (1) Functional completeness, (2) Sound verification, (3) Engineering hygiene, (4) Rationale & communication, (5) Full auditability.

Never claim a test exists or passed without executing it and showing the output.
