# Changelog

All notable changes to **The Tribunal** are documented in this file using [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) conventions. Timestamps are recorded in IST (`UTC+05:30`).

## [Unreleased]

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
