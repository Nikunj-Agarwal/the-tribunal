# Turn 03 — Runtime Debug Logger, Database & Financial Ledger, OpenRouter Client

## 1. Metadata
- **Turn:** 03
- **Timestamp (IST):** 2026-12-18 02:20 IST (`+05:30`)
- **Branch:** `main`
- **Scope:** Runtime debug logger with secret redaction (`src/core/logging.py`), sync SQLAlchemy 2.0 database & financial ledger (`src/db/__init__.py`, `src/db/models.py`, `src/db/session.py`, `src/db/repository.py`), async OpenRouter client (`src/core/openrouter.py`), manual live smoke CLI (`src/scripts/smoke_openrouter.py`), mocked unit tests (`tests/test_db_and_openrouter.py`), Turn 2 commit SHA backfill (`c9e1a04`), and Turn 3 audit docs. No Stage 1/2 orchestrator, FastAPI routes, Gate B semantic auditor, or frontend UI yet.

## 2. Intent & Specification Reference
- **Goal:** Implement structured secret-redacting runtime logging, SQLite/PostgreSQL persistence with financial spend accounting and budget guards, resilient async OpenRouter execution with 1-to-1 ledger accuracy and bounded Gate A retries, a manual live smoke CLI, and fully mocked unit test proof.
- **Spec References:**
  - `AGENTS.md` (Invariants 3, 4, 5; Section 2 secrets & `mypy --strict src`; Section 4 verification & audit checklist)
  - `SPEC.md` Sections 3, 4, 6 (`45s`/`60s` timeouts, `max_retries=2` with exact failed rule feedback, `$0.15`/`$1.00`/`$4.00` caps, `80%` alert / `100%` `BUDGET_EXCEEDED` block)
  - `docs/DECISIONS.md` (ADR-002: SQLite Locally + Free Render PostgreSQL via `DATABASE_URL`; ADR-004: OpenRouter Usage Accounting + `$4.00` Hard Server Cap)

## 3. Summarized Transcript
- **Turn 2 Completion:**
  - Committed Turn 2 deliverables on `main` (`c9e1a04`: isolated context builders, Gate A validators, roadmap, and unit tests).
- **Turn 3 Swarm Execution & Architectural Decisions (Board #1–#10):**
  - **Runtime Debug Logger (`src/core/logging.py`, #2, #6):** Implemented `configure_logging`, `get_logger`, `REDACTED_MARKER`, `redact_secrets`, `SecretRedactionFilter`, and `RedactingFormatter`. Logs `DEBUG` to rotating `logs/tribunal.log` and `INFO` to console while tagging managed handlers (`_tribunal_managed`) so `pytest` `caplog` is never clobbered. Dynamically scrubs `OPENROUTER_API_KEY`, `extra_secrets`, `Authorization: Bearer ...`, and `sk-or-...` tokens across `msg`, `args`, and formatted `exc_info` tracebacks.
  - **Database & Financial Ledger (`src/db/`, #2, #6):** Built sync SQLAlchemy 2.0 persistence (`session_factory` with `expire_on_commit=False`, no `aiosqlite`). Normalized `postgres://` and `postgresql://` prefixes to `postgresql+psycopg://`, added SQLite directory auto-creation and WAL/FK pragmas (`StaticPool` for `:memory:`), and implemented `UTCDateTime` `TypeDecorator` alongside 5 ORM models (`CaseRecord`, `RunRecord`, `AgentOutputRecord` with `UniqueConstraint("run_id", "role_id")`, `LedgerEntryRecord`, `HumanJudgmentRecord`). Added `record_ledger_entry` (syncing `RunRecord.total_cost_usd` in the same transaction) and `get_spend_summary` (`SpendSummary`) using `Decimal(str(...))` arithmetic for exact 80% alert / 100% cap evaluation over UTC day boundaries.
  - **OpenRouter Client & Manual Smoke CLI (`src/core/openrouter.py`, `src/scripts/smoke_openrouter.py`, #3, #7):** Implemented `OpenRouterClient` (`chat_completion`, `call_advocate`, `call_judge`) and `resolve_model_selection`. Used short-lived `session_factory` scopes synchronously via `_with_db_session` around `_check_budget_guard` and `_record_ledger` so zero open SQLAlchemy `Session` instances are ever held across `await`. Enforced pre-call `BUDGET_BLOCKED` guard (`0` HTTP calls), `X-Title: The Tribunal`, `usage={"include": True}`, `response_format={"type": "json_object"}`, `max_tokens=4096`, temperatures `0.3` (advocate) / `0.1` (judge), timeouts `45.0s`/`60.0s`/`30.0s`, single fallback on `429`/`502`/`503`/`504`/timeout/transport errors (no fallback on `4xx`), and defensive `usage.cost=None`/missing fallback (`WARNING` + `0.0`). In `_call_validated_agent`, deferred HTTP 200 ledger writes until Gate A completes so every outbound HTTP request writes exactly 1 `ledger_entries` row (`SUCCEEDED`, `RETRIED`, or `FAILED`), and built Gate A retries (`max_retries=2`) appending only exact `- [CODE] field: message` lines without echoing invalid prior assistant text. Added manual-only `src/scripts/smoke_openrouter.py` CLI (never imported/run by pytest).
  - **Mocked Unit Tests & Independent Audit (`tests/test_db_and_openrouter.py`, #4, #5, #8, #9):** Authored 12 mocked tests using in-memory SQLite, `httpx.MockTransport`, and `tmp_path` with zero live API calls and zero writes to `logs/` or `data/`. Independent `@verifier` audit (#9) passed with 0 defects across all invariants; `@audit-docs` (#10) backfilled `c9e1a04` and recorded Turn 3 audit docs while holding Turn 3 commit/push for review.

## 4. Files Created / Modified
- **Created:**
  - `src/core/logging.py`
  - `src/db/__init__.py`
  - `src/db/models.py`
  - `src/db/session.py`
  - `src/db/repository.py`
  - `src/core/openrouter.py`
  - `src/scripts/smoke_openrouter.py`
  - `tests/test_db_and_openrouter.py`
  - `docs/history/2026-12-18_0220_turn-03_db-ledger-and-openrouter.md`
- **Modified:**
  - `CHANGELOG.md` (prepended Turn 03 entry under `## [Unreleased]`)
  - `docs/AUDIT_TRAIL.md` (backfilled Turn 2 SHA `c9e1a04` and added Turn 03 row)
  - `docs/ROADMAP.md` (marked Turn 2 commit `c9e1a04`, checked off Turn 3 with mocked test pass status and manual `smoke_openrouter.py` readiness)

## 5. Exact Verification Gate Outputs
*(Verbatim outputs from independent `@verifier` audit in board #9)*

### `.venv\Scripts\python.exe -m mypy --strict src`
```text
Success: no issues found in 15 source files
```

### `.venv\Scripts\python.exe -m pytest -v`
```text
============================= test session starts =============================
platform win32 -- Python 3.12.9, pytest-9.2.0, pluggy-1.7.0 -- D:\Plaksha_sem7\Course_work\Agentic\the-tribunal\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: D:\Plaksha_sem7\Course_work\Agentic\the-tribunal
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0, asyncio-1.5.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=function, asyncio_default_test_loop_scope=function
collecting ... collected 38 items

tests/test_assets.py::test_validate_all_assets_succeeds PASSED           [  2%]
tests/test_assets.py::test_canonical_case_facts_f1_to_f8 PASSED          [  5%]
tests/test_assets.py::test_advocates_disable_blind_spot_injection_and_grey_worm_has_hindsight_guard PASSED [  7%]
tests/test_assets.py::test_judges_and_arendt_banned_phrase PASSED        [ 10%]
tests/test_assets.py::test_models_config_presets_and_budget PASSED       [ 13%]
tests/test_assets.py::test_judge_ruling_field_order_puts_question_analysis_before_verdict PASSED [ 15%]
tests/test_assets.py::test_grounded_point_requires_guess_label_when_prediction_true PASSED [ 18%]
tests/test_assets.py::test_advocate_brief_requires_exactly_three_arguments PASSED [ 21%]
tests/test_db_and_openrouter.py::test_database_url_normalization_and_sqlite_directory_creation PASSED [ 23%]
tests/test_db_and_openrouter.py::test_secret_redaction_in_log_file_and_exception_tracebacks PASSED [ 26%]
tests/test_db_and_openrouter.py::test_orm_crud_dedup_uniqueness_and_spend_summary PASSED [ 28%]
tests/test_db_and_openrouter.py::test_budget_guard_blocks_run_daily_and_lifetime_caps_with_zero_http_calls PASSED [ 31%]
tests/test_db_and_openrouter.py::test_openrouter_contract_and_defensive_cost_parsing PASSED [ 34%]
tests/test_db_and_openrouter.py::test_model_fallback_recovers_on_retryable_errors[primary_step0-HTTP_503] PASSED [ 36%]
tests/test_db_and_openrouter.py::test_model_fallback_recovers_on_retryable_errors[primary_step1-HTTP_429] PASSED [ 39%]
tests/test_db_and_openrouter.py::test_model_fallback_recovers_on_retryable_errors[primary_step2-OPENROUTER_TIMEOUT] PASSED [ 42%]
tests/test_db_and_openrouter.py::test_model_fallback_both_failing_and_non_retryable_401 PASSED [ 44%]
tests/test_db_and_openrouter.py::test_gate_a_retry_recovers_without_echoing_invalid_assistant_text PASSED [ 47%]
tests/test_db_and_openrouter.py::test_gate_a_retry_exhaustion_after_two_retries_for_advocate_and_judge PASSED [ 50%]
tests/test_db_and_openrouter.py::test_explicit_one_to_one_ledger_accuracy_combined_fallback_and_gate_a_retry PASSED [ 52%]
tests/test_gate_a.py::test_advocate_brief_valid_at_exact_120_words PASSED [ 55%]
tests/test_gate_a.py::test_advocate_closing_121_words_fails PASSED       [ 57%]
tests/test_gate_a.py::test_advocate_position_sentence_counts PASSED      [ 60%]
tests/test_gate_a.py::test_invalid_fact_id_rejected_for_advocate_and_judge PASSED [ 63%]
tests/test_gate_a.py::test_judge_valid_and_verdict_enum_enforced PASSED  [ 65%]
tests/test_gate_a.py::test_judge_question_analysis_count_and_nonempty_check PASSED [ 68%]
tests/test_gate_a.py::test_arendt_banned_phrase_rejected PASSED          [ 71%]
tests/test_gate_a.py::test_mill_fabricated_numbers_rejected_while_qualitative_passes PASSED [ 73%]
tests/test_gate_a.py::test_thinker_impersonation_rejected PASSED         [ 76%]
tests/test_gate_a.py::test_hindsight_and_book_entities_scoped_to_trb_js_001 PASSED [ 78%]
tests/test_gate_a.py::test_safe_parsers_handle_fences_malformed_json_and_schema_errors PASSED [ 81%]
tests/test_isolation.py::test_asset_bundle_and_cross_os_canonical_sha256 PASSED [ 84%]
tests/test_isolation.py::test_advocate_isolation_and_blind_spot_suppression PASSED [ 86%]
tests/test_isolation.py::test_advocate_blind_spots_injected_only_when_flag_explicitly_true PASSED [ 89%]
tests/test_isolation.py::test_judge_isolation_by_signature_and_payload PASSED [ 92%]
tests/test_isolation.py::test_judge_barrier_rejects_missing_or_invalid_briefs_and_order PASSED [ 94%]
tests/test_isolation.py::test_xml_fence_breakout_sanitization PASSED     [ 97%]
tests/test_isolation.py::test_isolation_proof_builders PASSED            [100%]

============================= 38 passed in 2.14s ==============================
```

### `.venv\Scripts\python.exe -m src.scripts.validate_assets`
```text
PASS ChargeSheet: assets\cases\trb-js-001.json (8 facts)
PASS AdvocateRole: assets\roles\advocates\daenerys_targaryen.v1.json (daenerys_targaryen v1.0)
PASS AdvocateRole: assets\roles\advocates\grey_worm.v1.json (grey_worm v1.0)
PASS AdvocateRole: assets\roles\advocates\jon_snow.v1.json (jon_snow v1.0)
PASS AdvocateRole: assets\roles\advocates\tyrion_lannister.v1.json (tyrion_lannister v1.0)
PASS JudgeRole: assets\roles\judges\judge_a_kant.v1.json (judge_a_kant v1.0)
PASS JudgeRole: assets\roles\judges\judge_b_mill.v1.json (judge_b_mill v1.0)
PASS JudgeRole: assets\roles\judges\judge_c_arendt.v1.json (judge_c_arendt v1.0)
PASS ModelsConfig: config\models.json (2 presets)
All 9 asset checks passed.
```

### `git status --short` *(pre-audit-docs verification snapshot from #9)*
```text
?? src/core/logging.py
?? src/core/openrouter.py
?? src/db/
?? src/scripts/smoke_openrouter.py
?? tests/test_db_and_openrouter.py
```

## 6. Open Risks / Next Turn Handoff
- **Manual Live OpenRouter Smoke Check Pending `.env`:** `src/scripts/smoke_openrouter.py` (`python -m src.scripts.smoke_openrouter`) is implemented and ready pending a local `.env` containing `OPENROUTER_API_KEY` to run the controlled 1-call live verification (~$0.002). All automated Turn 3 checks ran 100% mocked via in-memory SQLite and `httpx.MockTransport` with zero live API calls, `logs/` containing only `.gitkeep`, and `data/` absent.
- **Turn 4 Scope:** Build `src/core/orchestrator.py` (parallel Stage 1 Advocates via `asyncio.gather(..., return_exceptions=True)` -> strict barrier -> parallel Stage 2 Judges; loud failure persistence; single-agent retry; `simulate_failure_role` test hook), `src/api/` (`GET /api/cases/canonical`, `GET /api/models`, `POST/GET /api/runs`, `GET /api/runs/{id}/stream` SSE, `POST /api/runs/{id}/retry/{role_id}`, `POST /api/runs/{id}/human-judgment`), and `tests/test_failure_modes.py` (failed advocate blocks Stage 2; failed judge leaves peers intact with `PARTIAL_FAILURE` + loud `FAILED`; budget exceeded blocks paid calls).
