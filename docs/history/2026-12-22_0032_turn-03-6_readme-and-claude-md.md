# Turn 03.6 — Checkpoint Fix: `README.md` & `CLAUDE.md`

- **Turn:** 03.6
- **Timestamp (IST):** 2026-12-22 00:32 IST (`+05:30`)
- **Branch:** `main` *(per-turn branches begin in Turn 4: `turn-4-orchestrator-api`)*
- **Commit SHA:** `PENDING` *(commit/push intentionally held pending user review)*

## 1. Functional completeness
- **`README.md` (67 lines):** Created at repo root targeting course reviewers and engineers. Includes 1-paragraph overview, Python 3.12 `.venv` + `pip install -e ".[dev]" --retries 1 --timeout 3` + `.env.example` copy commands (Windows PowerShell and Unix), exact current verification table (`validate_assets`, `pytest -v`, `mypy --strict src`, `ruff check src tests`, `pre_commit_check`, manual `smoke_openrouter`), truthful Turn 1–3.5 build status (explicitly noting no server/UI entrypoint exists yet), and relative navigation table linking `SPEC.md`, `DESIGN_SPEC.md`, `AGENTS.md`, `docs/COORDINATION_DESIGN.md`, `docs/DECISIONS.md`, `docs/LESSONS_LEARNED.md`, `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`, and `CHANGELOG.md`.
- **`CLAUDE.md`:** Created minimal root adapter importing `@AGENTS.md` and pointing to `docs/LESSONS_LEARNED.md` without duplicating rules.
- **Audit sync:** Backfilled Turn 3.5 SHA `9c5946a` in `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`, added Turn 3.6 (`[x]`, SHA `PENDING`), and prepended Turn 03.6 in `CHANGELOG.md`.

## 2. Sound verification
All 5 verification gates from `AGENTS.md` Section 4 passed (`exit 0`) inside `.venv` on Python 3.12.9:

### `.venv\Scripts\python.exe -m ruff check src tests`
```text
All checks passed!
```

### `.venv\Scripts\python.exe -m mypy --strict src`
```text
Success: no issues found in 16 source files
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
collecting ... collected 41 items

tests/test_assets.py::test_validate_all_assets_succeeds PASSED           [  2%]
tests/test_assets.py::test_canonical_case_facts_f1_to_f8 PASSED          [  4%]
tests/test_assets.py::test_advocates_disable_blind_spot_injection_and_grey_worm_has_hindsight_guard PASSED [  7%]
tests/test_assets.py::test_judges_and_arendt_banned_phrase PASSED        [  9%]
tests/test_assets.py::test_models_config_presets_and_budget PASSED       [ 12%]
tests/test_assets.py::test_judge_ruling_field_order_puts_question_analysis_before_verdict PASSED [ 14%]
tests/test_assets.py::test_grounded_point_requires_guess_label_when_prediction_true PASSED [ 17%]
tests/test_assets.py::test_advocate_brief_requires_exactly_three_arguments PASSED [ 19%]
tests/test_db_and_openrouter.py::test_database_url_normalization_and_sqlite_directory_creation PASSED [ 21%]
tests/test_db_and_openrouter.py::test_secret_redaction_in_log_file_and_exception_tracebacks PASSED [ 24%]
tests/test_db_and_openrouter.py::test_orm_crud_dedup_uniqueness_and_spend_summary PASSED [ 26%]
tests/test_db_and_openrouter.py::test_budget_guard_blocks_run_daily_and_lifetime_caps_with_zero_http_calls PASSED [ 29%]
tests/test_db_and_openrouter.py::test_openrouter_contract_and_defensive_cost_parsing PASSED [ 31%]
tests/test_db_and_openrouter.py::test_model_fallback_recovers_on_retryable_errors[primary_step0-HTTP_503] PASSED [ 34%]
tests/test_db_and_openrouter.py::test_model_fallback_recovers_on_retryable_errors[primary_step1-HTTP_429] PASSED [ 36%]
tests/test_db_and_openrouter.py::test_model_fallback_recovers_on_retryable_errors[primary_step2-OPENROUTER_TIMEOUT] PASSED [ 39%]
tests/test_db_and_openrouter.py::test_model_fallback_both_failing_and_non_retryable_401 PASSED [ 41%]
tests/test_db_and_openrouter.py::test_gate_a_retry_recovers_without_echoing_invalid_assistant_text PASSED [ 43%]
tests/test_db_and_openrouter.py::test_gate_a_retry_exhaustion_after_two_retries_for_advocate_and_judge PASSED [ 46%]
tests/test_db_and_openrouter.py::test_explicit_one_to_one_ledger_accuracy_combined_fallback_and_gate_a_retry PASSED [ 48%]
tests/test_gate_a.py::test_advocate_brief_valid_at_exact_120_words PASSED [ 51%]
tests/test_gate_a.py::test_advocate_closing_121_words_fails PASSED       [ 53%]
tests/test_gate_a.py::test_advocate_position_sentence_counts PASSED      [ 56%]
tests/test_gate_a.py::test_invalid_fact_id_rejected_for_advocate_and_judge PASSED [ 58%]
tests/test_gate_a.py::test_judge_valid_and_verdict_enum_enforced PASSED  [ 60%]
tests/test_gate_a.py::test_judge_question_analysis_count_and_nonempty_check PASSED [ 63%]
tests/test_gate_a.py::test_arendt_banned_phrase_rejected PASSED          [ 65%]
tests/test_gate_a.py::test_mill_fabricated_numbers_rejected_while_qualitative_passes PASSED [ 68%]
tests/test_gate_a.py::test_thinker_impersonation_rejected PASSED         [ 70%]
tests/test_gate_a.py::test_hindsight_and_book_entities_scoped_to_trb_js_001 PASSED [ 73%]
tests/test_gate_a.py::test_safe_parsers_handle_fences_malformed_json_and_schema_errors PASSED [ 75%]
tests/test_isolation.py::test_asset_bundle_and_cross_os_canonical_sha256 PASSED [ 78%]
tests/test_isolation.py::test_advocate_isolation_and_blind_spot_suppression PASSED [ 80%]
tests/test_isolation.py::test_advocate_blind_spots_injected_only_when_flag_explicitly_true PASSED [ 82%]
tests/test_isolation.py::test_judge_isolation_by_signature_and_payload PASSED [ 85%]
tests/test_isolation.py::test_judge_barrier_rejects_missing_or_invalid_briefs_and_order PASSED [ 87%]
tests/test_isolation.py::test_xml_fence_breakout_sanitization PASSED     [ 90%]
tests/test_isolation.py::test_isolation_proof_builders PASSED            [ 92%]
tests/test_pre_commit.py::test_secret_scanner_catches_fake_openrouter_key_in_non_test_file PASSED [ 95%]
tests/test_pre_commit.py::test_secret_scanner_flags_env_files_and_allows_env_example PASSED [ 97%]
tests/test_pre_commit.py::test_secret_scanner_passes_clean_files_binaries_and_test_files PASSED [100%]

============================= 41 passed in 0.73s ==============================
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

### `.venv\Scripts\python.exe -m src.scripts.pre_commit_check`
```text
=== Staged Secret Scan ===
PASS Staged secret scan (0 staged file(s) checked)
=== ruff check src tests ===
All checks passed!
PASS ruff check src tests
=== mypy --strict src ===
Success: no issues found in 16 source files
PASS mypy --strict src
=== validate_assets ===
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
PASS validate_assets
```

## 3. Engineering hygiene
- Zero code, schema, asset, or test files modified.
- `README.md` is 67 lines (well under the ~130-line target), contains zero unimplemented FastAPI/uvicorn server commands, and references `.env.example` accurately (`OPENROUTER_API_KEY`, `DATABASE_URL=sqlite:///./data/tribunal.db`).
- `CLAUDE.md` delegates cleanly via `@AGENTS.md` to avoid drift between instruction files.

## 4. Rationale & communication
- Resolved the automated `@reviewer` finding directly on `main` as Turn 3.6 so a reviewer opening the repository lands immediately on working setup/verification commands and navigation links before Turn 4 begins.
- Deferred Turn 8's final live-URL README update (architecture diagram, Render URL, `docs/BENCHMARK.md` link) as tracked in `docs/ROADMAP.md`.

## 5. Full auditability
- **Files created:** `README.md`, `CLAUDE.md`, `docs/history/2026-12-22_0032_turn-03-6_readme-and-claude-md.md`.
- **Files modified:** `CHANGELOG.md`, `docs/AUDIT_TRAIL.md` (Turn 3.5 SHA `9c5946a` backfilled), `docs/ROADMAP.md` (Turn 3.5 SHA `9c5946a` backfilled, Turn 3.6 checked off).
- **Open risks:** Uncommitted working tree awaiting approval to stage, re-run `pre_commit_check` over staged blobs, commit, and push to `origin/main`. Note: the user's Turn 3.6 request ended right after the `CLAUDE.md` snippet (missing the closing code fence); no commit or push was assumed.
