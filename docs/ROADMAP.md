# ROADMAP.md — The Tribunal End-to-End Build Plan

**Course:** Agentic Software Engineering (Plaksha University, Dec 2026)  
**Repo:** `https://github.com/Nikunj-Agarwal/the-tribunal`  
**Stack:** Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2.0 (SQLite local / Render Postgres prod) · OpenRouter · Single-Origin HTML/Tailwind/JS  
**Budget Guard:** $5.00 OpenRouter key → hard server cap at $4.00 lifetime / $1.00 daily / $0.15 per run  

## Milestones
- **Checkpoint (22 Dec, 12:00 IST):** Public repo with `SPEC.md`, `DESIGN_SPEC.md`, `AGENTS.md`, `docs/DECISIONS.md`, `docs/AUDIT_TRAIL.md`, verified core engine + DB/OpenRouter ledger, and clean commit history.
- **Final Submission (24 Dec, 23:59 IST):** Deployed live web app on Render + public repo with full audit trail, verification suite, and HR model benchmark.

---

## Turn-by-Turn Execution Plan

- [x] **Turn 1 — Scaffold, Specs, Canonical Assets & Audit Trail** *(Commit `b26ace2`)*
  - Repo setup, `AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`, `docs/DECISIONS.md`, `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, `docs/history/`.
  - Verbatim `TRB-JS-001` Charge Sheet (`F1–F8`), 7 versioned role JSONs, `config/models.json`, Pydantic v2 schemas, `validate_assets.py`.

- [x] **Turn 2 — Isolated Context Builder, Gate A Validators & Unit Tests** *(Verified — Fri 18 Dec, pending commit)*
  - `src/core/assets.py` (typed loaders + canonical cross-OS SHA-256 hashing).
  - `src/core/context_builder.py` (structural isolation by signature, XML fencing + tag escaping, isolation proof generator).
  - `src/core/gate_a.py` (deterministic schema, word-limit, 1-sentence, `F#` grounding, Arendt/Mill/impersonation/hindsight validators + safe JSON parsers).
  - `tests/test_isolation.py` & `tests/test_gate_a.py`.

- [ ] **Turn 3 — Database, Financial Ledger, Runtime Logging & OpenRouter Client** *(Sat 19 Dec)*
  - `src/core/logging.py` (structured runtime debug logger -> `logs/tribunal.log`, redacting API keys).
  - `src/db/` (SQLAlchemy models for `cases`, `runs`, `agent_outputs`, `ledger_entries`, `human_judgments`; SQLite locally / Postgres via `DATABASE_URL`).
  - `src/core/openrouter.py` (async `httpx` client, fallback model chain, exact `usage.cost` ledger logging, 80%/100% budget cap enforcement, bounded retry with Gate A feedback).
  - Mocked unit tests + 1 controlled live OpenRouter smoke check (~$0.002).
  - *Checkpoint safety line: repo is already Checkpoint-ready after Turn 3.*

- [ ] **Turn 4 — 2-Stage Orchestrator, FastAPI Backend & SSE Streaming** *(Sun 20 Dec)*
  - `src/core/orchestrator.py` (parallel Stage 1 Advocates → strict barrier → parallel Stage 2 Judges; loud failure persistence; single-agent retry; `simulate_failure_role` test hook).
  - `src/api/` (`GET /api/cases/canonical`, `GET /api/models`, `POST/GET /api/runs`, `GET /api/runs/{id}/stream` SSE, `POST /api/runs/{id}/retry/{role_id}`, `POST /api/runs/{id}/human-judgment`).
  - `tests/test_failure_modes.py` (failed advocate blocks Stage 2; failed judge leaves peers intact + loud `FAILED`; budget exceeded blocks paid calls).

- [ ] **Turn 5 — Frontend UI Strictly Matching `DESIGN_SPEC.md`** *(Mon 21 Dec — Co-evolution polish before Checkpoint)*
  - `src/static/index.html` + `src/static/app.js` served by FastAPI.
  - Preloaded `TRB-JS-001` + Custom Charge Sheet editor, live 2-stage SSE progress board, 3 equal-width unmerged Judge columns with clickable `F1–F8` chips, 2×2 expandable Advocate grid, loud red `FAILED` cards + retry buttons, Human Judgment panel, Audit/Cost/Isolation Proof drawer.
  - **22 Dec 12:00 IST — SUBMIT CHECKPOINT.**

- [ ] **Turn 6 — Gate B Semantic Auditor, Critic Audit & HR Model Benchmarks** *(Tue 22 Dec)*
  - `src/core/gate_b.py` (isolated cheap model checking `must_admit`, `must_not`, subtle hindsight, guess labeling).
  - `evals/eval_order_bias.py` (defense-first vs. prosecution-first judge flip-rate check).
  - `evals/eval_models.py` (3–5 runs comparing `economy` vs. `frontier_judges` on competence, p95 latency, and cost) -> documented in `docs/BENCHMARK.md`.
  - Independent read-only Critic pass over full codebase against `SPEC.md` and Session 7–8 principles.

- [ ] **Turn 7 — Security Hardening, Rate Limiting & Live Render Deployment** *(Wed 23 Dec)*
  - IP rate limiting (`10 runs/hour/IP`), secret/header audit, CORS/XSS check on rendered LLM markdown/text (strict `textContent` / escaping — never unsafe `innerHTML`).
  - `render.yaml` / `Dockerfile` + deploy to Render Free Web Service + Render Free PostgreSQL.
  - End-to-end live verification in incognito browser (canonical run, custom charge sheet, simulated Judge B failure, reload persistence).

- [ ] **Turn 8 — Audience-Scoped `README.md` & Final Audit** *(Thu 24 Dec)*
  - Concise `README.md` (named audience: course reviewer / engineer; live URL, architecture diagram, local setup, links to `SPEC.md`, `DESIGN_SPEC.md`, `DECISIONS.md`, `AUDIT_TRAIL.md`, `BENCHMARK.md`).
  - Fresh-clone setup verification + final tag + **24 Dec 23:59 IST FINAL SUBMISSION**.
