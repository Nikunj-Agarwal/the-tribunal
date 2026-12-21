# Turn 03.5 — Checkpoint Polish: Linter Gate, Coordination Design & Governance Alignment

- **Turn:** 03.5
- **Timestamp (IST):** 2026-12-22 00:09 IST (`+05:30`)
- **Branch:** `main` *(per-turn branches begin in Turn 4: `turn-4-orchestrator-api`)*
- **Commit SHA:** `PENDING` *(commit/push intentionally held for human review)*

## 1. Functional completeness
- **Linter gate (`pyproject.toml`):** Added `ruff>=0.14.0` to `[project.optional-dependencies] dev` (installed `ruff-0.17.8` in `.venv`), configured `[tool.ruff]` (`target-version = "py312"`, `line-length = 100`, `exclude = [".venv", "data", "reference"]`) and `[tool.ruff.lint]` (`select = ["E", "W", "F", "I", "B"]`), and resolved all 59 pre-existing lint items across `src/` and `tests/` with zero behavior change.
- **Lessons learned (`docs/LESSONS_LEARNED.md`):** Recorded 7 generalizable engineering rules distilled from Turns 1–3.
- **Pre-orchestration coordination design (`docs/COORDINATION_DESIGN.md`):** Completed all 5 required sections before Turn 4 (`orchestrator.py`, FastAPI routes, SSE `RunEventBus`).
- **Specs & governance (`SPEC.md`, `AGENTS.md`):** Added `SPEC.md` Section 1.5 (user model, stakeholders, out-of-scope, architectural fixed points incl. `Protocol` + `Budget` artifacts and latency `min`/`median`/`p95`/`max`, 4 prompt-injection bounds, pitfalls) while preserving Sections 2–7; updated `AGENTS.md` Sections 1, 3, and 4 to stay lean while adding single-client/one-home/append-only rules, `LESSONS_LEARNED.md`, branch-per-turn workflow, `ruff` + `pre_commit_check`, and the 5-heading Merge-Readiness Pack.
- **Pre-commit check & unit tests (`src/scripts/pre_commit_check.py`, `tests/test_pre_commit.py`):** Added staged Git blob scanner (`.env` files excluding `.env.example`, OpenRouter key regex `sk-or-v1-[A-Za-z0-9._-]{10,}` on non-test text files) plus `ruff`, `mypy --strict src`, and `validate_assets` runners via `sys.executable`. Added 3 unit tests validating secret detection, `.env` flagging, and clean/binary/test-path exemptions.
- **Audit trail & roadmap sync:** Backfilled Turn 3 commit SHA `cbbe085` in `docs/AUDIT_TRAIL.md` and `docs/ROADMAP.md`; added Turn 3.5 (`[x]`) and updated Turns 4–8 (per-turn branches, `protocol`+`budget` artifacts, latency distribution, Stage 3 `diverse_panel` 1→2→7, Turn 6 Whole-Codebase Decay Audit); updated `CHANGELOG.md`.
- **Scope respected:** No FastAPI routes, `orchestrator.py`, or frontend UI files were created; no commit or push executed.

## 2. Sound verification
All 5 verification gates passed (`exit 0`) inside `.venv` on Python 3.12.9:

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
tests/test_assets.py::test_judges_and_arendt_banned_phrase PASSED        [ 10%]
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

============================= 41 passed in 1.15s ==============================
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
- **Zero-behavior-change lint cleanup:** Wrapped long lines using implicit string concatenation (preserving exact prompt text and assertions byte-for-byte), ran `ruff check --select I --fix src/core/openrouter.py`, removed two unused test imports (`LedgerEntryRecord`, `RunRecord`) in `tests/test_db_and_openrouter.py`, and replaced two `setattr(..., "_tribunal_managed", True)` calls in `src/core/logging.py` with direct assignments (`# type: ignore[attr-defined]`) to satisfy both `ruff` (`B010`) and `mypy --strict`.
- **Safe pip install:** Observed `global.extra-index-url='https://pypi.ngc.nvidia.com'` in `pip config list` and installed `ruff-0.17.8` with `PIP_CONFIG_FILE=NUL` and `--retries 1 --timeout 3` so installs fail fast if a mirror is unreachable.
- **Staged blob scanning:** `pre_commit_check.py` inspects the actual staged Git index blobs (`git show :<path>` with `-z` NUL-delimited path enumeration) rather than only working-tree copies, skips binary files (`\x00` check), exempts `tests/` from fake-key matches, flags `.env` / `.env.*` (allowing `.env.example`), and invokes tools via `sys.executable`.
- **Clean output flushing:** Added `flush=True` on `pre_commit_check.py` prints so headers appear in chronological order alongside subprocess output.

## 4. Rationale & communication
- **Pre-orchestration design lock:** Writing `docs/COORDINATION_DESIGN.md` before `src/core/orchestrator.py` ensures Stage 1 barrier enforcement, typed Pydantic handoffs, SSE `RunEventBus` transitions, explicit rejection of simplified fallback verdicts, and cost/latency targets are agreed before concurrent code exists.
- **Module 13 completion:** Adding `ruff` completes all 5 verification check types alongside `pytest`, `mypy --strict`, manual review, and acceptance gates.
- **Why `flush=True` and `sys.executable`:** Using `sys.executable -m ...` prevents running wrong global tools outside `.venv`; `flush=True` avoids buffered header reordering across subprocess streams.
- **Next-turn handoff:** Ready for commit of Turn 3.5 on `main`, followed by branching `turn-4-orchestrator-api` for `src/core/orchestrator.py`, FastAPI endpoints (paired `protocol` + `budget` artifacts with `min`/`median`/`p95`/`max` latency), `RunEventBus` SSE streaming, and `tests/test_failure_modes.py`.

## 5. Full auditability
- **Spec & ADR alignment:** `SPEC.md` Section 1.5, `AGENTS.md` Sections 1/3/4, `docs/LESSONS_LEARNED.md`, `docs/COORDINATION_DESIGN.md`, `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md` (Turn 3 SHA `cbbe085` backfilled), `CHANGELOG.md`.
- **Files created:**
  - `docs/LESSONS_LEARNED.md`
  - `docs/COORDINATION_DESIGN.md`
  - `src/scripts/pre_commit_check.py`
  - `tests/test_pre_commit.py`
  - `docs/history/2026-12-22_0009_turn-03-5_checkpoint-polish.md`
- **Files modified:**
  - `pyproject.toml`, `SPEC.md`, `AGENTS.md`, `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`, `CHANGELOG.md`
  - `src/core/context_builder.py`, `src/core/gate_a.py`, `src/core/logging.py`, `src/core/openrouter.py`, `src/db/repository.py`, `src/scripts/smoke_openrouter.py`, `src/scripts/validate_assets.py`
  - `tests/test_assets.py`, `tests/test_db_and_openrouter.py`, `tests/test_gate_a.py`, `tests/test_isolation.py`
- **Open risks:**
  - Manual live OpenRouter smoke check (`python -m src.scripts.smoke_openrouter`) remains pending a local `.env` containing `OPENROUTER_API_KEY` (all automated tests remain 100% mocked).
  - Turn 3.5 is verified with `0` staged files in `pre_commit_check`; re-running `python -m src.scripts.pre_commit_check` after `git add` before committing will scan every staged Turn 3.5 blob directly.
  - Note: `src/scripts/pre_commit_check.py` and `tests/test_pre_commit.py` pass `ruff`, `mypy --strict`, and `pytest`; verify `pre_commit_check` again once `turn-4-orchestrator-api` stages new files.
