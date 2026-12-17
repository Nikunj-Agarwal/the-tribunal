# Turn 02 — Isolated Context Builder, Gate A Validators & Unit Tests

## 1. Metadata
- **Turn:** 02
- **Timestamp (IST):** 2026-12-18 01:46 IST (`+05:30`)
- **Branch:** `main`
- **Scope:** Pure Python core (`src/core/assets.py`, `src/core/context_builder.py`, `src/core/gate_a.py`), `docs/ROADMAP.md`, Turn 1 audit backfill (`b26ace2`), and comprehensive isolation + Gate A unit tests (`tests/test_isolation.py`, `tests/test_gate_a.py`). No OpenRouter calls, database, or FastAPI routes yet.

## 2. Intent & Specification Reference
- **Goal:** Implement structural isolation by function signature, deterministic cross-OS asset hashing, XML prompt-injection fencing, auditable isolation proof generation, and deterministic Gate A schema/content validators with full unit test proof.
- **Spec References:**
  - `AGENTS.md` (Invariants 1, 3, 4; Section 4 audit checklist)
  - `SPEC.md` Sections 2–4 (Stage 1/2 isolation & barrier, `AdvocateBrief` and `JudgeRuling` schemas, Gate A hard rules)
  - `docs/DECISIONS.md` (ADR-003: Structural Isolation by Function Signature)

## 3. Summarized Transcript
- **Turn 1 Completion & Remote Push:**
  - Attached `origin -> https://github.com/Nikunj-Agarwal/the-tribunal.git`, committed 26 Turn 1 files (`b26ace2`), and pushed `main` to GitHub.
- **Plan-First Pass & Clarifications Raised by Antigravity:**
  - Proposed numbered Turn 2 plan covering `src/core/assets.py`, `src/core/context_builder.py`, `src/core/gate_a.py`, `tests/test_isolation.py`, and `tests/test_gate_a.py`.
  - Asked 3 design clarifications: (1) safe parser return signatures and `build_isolation_proof` shape, (2) Gate A boundary rules for `question_analysis` count vs exact text, abbreviation-aware 1-sentence `position`, and Mill numeric regexes, (3) cross-OS canonical SHA-256 hashing and `inject_blind_spots_into_prompt` handling.
- **Human / Architect Approvals & Additions:**
  - Approved `tuple[AdvocateBrief | None, GateAResult]` and `tuple[JudgeRuling | None, GateAResult]` parser returns.
  - Specified `build_advocate_isolation_proof` and `build_judge_isolation_proof` backed by a shared private helper returning `{stage, role_id, role_version, role_sha256, case_id, case_sha256, top_level_input_keys, included_brief_ids, excluded_peer_roles, blind_spots_injected}`.
  - Approved length-matched non-empty `question_analysis` validation, abbreviation-aware 1-sentence `position`, and fabricated-number regexes (adding `civilians|innocents`).
  - Directed `build_advocate_messages` to strictly respect `inject_blind_spots_into_prompt` (`False` omits `blind_spots`; `True` includes them) and record `blind_spots_injected` in the proof.
  - Added XML fence breakout sanitization (`<`/`>` escaped as `\u003c`/`\u003e` inside `<charge_sheet>` and `<brief>` JSON payloads) plus a breakout neutralization test.
  - Verified Turn 1 audit files and `logs/.gitkeep` are intact (with zero `.log` files yet), saved `docs/ROADMAP.md`, updated `AGENTS.md` Section 4, backfilled `b26ace2` in `docs/AUDIT_TRAIL.md`, and logged Turn 2 across `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, and `docs/history/` while holding Turn 2 commit/push for review.

## 4. Files Created / Modified
- **Created:**
  - `docs/ROADMAP.md`
  - `src/core/assets.py`
  - `src/core/context_builder.py`
  - `src/core/gate_a.py`
  - `tests/test_isolation.py`
  - `tests/test_gate_a.py`
  - `docs/history/2026-12-18_0146_turn-02_core-context-and-gate-a.md`
- **Modified:**
  - `AGENTS.md` (Section 4 updated to include checking off turns in `docs/ROADMAP.md`)
  - `CHANGELOG.md` (added Turn 02 entry)
  - `docs/AUDIT_TRAIL.md` (backfilled Turn 1 SHA `b26ace2` and added Turn 02 row)

## 5. Exact Verification Gate Outputs

### `mypy --strict src`
```text
Success: no issues found in 8 source files
```

### `pytest -v`
```text
============================= test session starts =============================
platform win32 -- Python 3.12.9, pytest-9.2.0, pluggy-1.7.0 -- D:\Plaksha_sem7\Course_work\Agentic\the-tribunal\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: D:\Plaksha_sem7\Course_work\Agentic\the-tribunal
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0, asyncio-1.5.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=function, asyncio_default_test_loop_scope=function
collecting ... collected 26 items

tests/test_assets.py::test_validate_all_assets_succeeds PASSED           [  3%]
tests/test_assets.py::test_canonical_case_facts_f1_to_f8 PASSED          [  7%]
tests/test_assets.py::test_advocates_disable_blind_spot_injection_and_grey_worm_has_hindsight_guard PASSED [ 11%]
tests/test_assets.py::test_judges_and_arendt_banned_phrase PASSED        [ 15%]
tests/test_assets.py::test_models_config_presets_and_budget PASSED       [ 19%]
tests/test_assets.py::test_judge_ruling_field_order_puts_question_analysis_before_verdict PASSED [ 23%]
tests/test_assets.py::test_grounded_point_requires_guess_label_when_prediction_true PASSED [ 26%]
tests/test_assets.py::test_advocate_brief_requires_exactly_three_arguments PASSED [ 30%]
tests/test_gate_a.py::test_advocate_brief_valid_at_exact_120_words PASSED [ 34%]
tests/test_gate_a.py::test_advocate_closing_121_words_fails PASSED       [ 38%]
tests/test_gate_a.py::test_advocate_position_sentence_counts PASSED      [ 42%]
tests/test_gate_a.py::test_invalid_fact_id_rejected_for_advocate_and_judge PASSED [ 46%]
tests/test_gate_a.py::test_judge_valid_and_verdict_enum_enforced PASSED  [ 50%]
tests/test_gate_a.py::test_judge_question_analysis_count_and_nonempty_check PASSED [ 53%]
tests/test_gate_a.py::test_arendt_banned_phrase_rejected PASSED          [ 57%]
tests/test_gate_a.py::test_mill_fabricated_numbers_rejected_while_qualitative_passes PASSED [ 61%]
tests/test_gate_a.py::test_thinker_impersonation_rejected PASSED         [ 65%]
tests/test_gate_a.py::test_hindsight_and_book_entities_scoped_to_trb_js_001 PASSED [ 69%]
tests/test_gate_a.py::test_safe_parsers_handle_fences_malformed_json_and_schema_errors PASSED [ 73%]
tests/test_isolation.py::test_asset_bundle_and_cross_os_canonical_sha256 PASSED [ 76%]
tests/test_isolation.py::test_advocate_isolation_and_blind_spot_suppression PASSED [ 80%]
tests/test_isolation.py::test_advocate_blind_spots_injected_only_when_flag_explicitly_true PASSED [ 84%]
tests/test_isolation.py::test_judge_isolation_by_signature_and_payload PASSED [ 88%]
tests/test_isolation.py::test_judge_barrier_rejects_missing_or_invalid_briefs_and_order PASSED [ 92%]
tests/test_isolation.py::test_xml_fence_breakout_sanitization PASSED     [ 96%]
tests/test_isolation.py::test_isolation_proof_builders PASSED            [100%]

============================= 26 passed in 0.25s ==============================
```

### `python -m src.scripts.validate_assets`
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

## 6. Open Risks / Next Turn Handoff
- **Turn 3 Scope:** Build `src/core/logging.py` (`logs/tribunal.log` with API key redaction), `src/db/` (SQLAlchemy models for `cases`, `runs`, `agent_outputs`, `ledger_entries`, `human_judgments`), `src/core/openrouter.py` (async client, fallback chain, usage accounting ledger writes, 80%/100% caps, bounded retries with Gate A error feedback), mocked unit tests, and 1 controlled live OpenRouter smoke test.
