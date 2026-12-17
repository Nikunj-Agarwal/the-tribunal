# Turn 01 — Project Scaffold & Canonical Versioned Assets

## 1. Metadata
- **Turn:** 01
- **Timestamp (IST):** 2026-12-18 01:32 IST (`+05:30`)
- **Branch:** `main`
- **Scope:** Project scaffold, specification baseline (`AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`, `docs/DECISIONS.md`), canonical case & role JSON assets (`ASSET 01–08`), `config/models.json`, strict Pydantic v2 schemas (`src/core/schemas.py`), asset validator (`src/scripts/validate_assets.py`), Turn 1 tests (`tests/test_assets.py`), and engineering audit/history structure. No application server or UI code written.

## 2. Intent & Specification Reference
- **Goal:** Establish the repository structure, locked specifications, verbatim canonical assets for Case `TRB-JS-001`, and schema validation gates before implementing runtime orchestration or API/UI code.
- **Spec References:**
  - `AGENTS.md` (Invariants 1–5, Golden Triad protocol, mandatory verification & audit gate)
  - `SPEC.md` Section 2 (`ChargeSheet` input contract), Section 4 (`AdvocateBrief`, `JudgeRuling`, `GroundedPoint`), Section 6 (`config/models.json` budget ceilings)
  - `docs/DECISIONS.md` (ADR-001 through ADR-005)
  - Source pack: `reference/The Tribunal_ the Jon Snow case asset pack.docx` (`ASSET 01–08`, gitignored)

## 3. Summarized Transcript
- **Architect / Human Prompt:**
  - Locked stack and deployment decisions: Python 3.11+ FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Single-Origin Static UI (HTML/Tailwind CDN/Vanilla JS); SQLite locally and free PostgreSQL on Render; OpenRouter models (`deepseek/deepseek-v4.1-flash-1214`, fallback `deepseek/deepseek-v4.1-flash-1017`, frontier judges `openai/gpt-6.2-sol` / `google/gemini-4-neon`); budget caps `$0.15/run`, `$1.00/day`, `$4.00` lifetime, `80%` alert.
  - Supplied `AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`, `docs/DECISIONS.md`, and the Turn 1 Plan-First prompt.
- **Antigravity Proposed Plan & Ambiguities Surfaced:**
  - Extracted and inspected `ASSET 01–08` verbatim from the `.docx` asset pack and presented a 6-step Turn 1 Plan with zero premature code/asset writes.
  - Surfaced 3 concrete questions:
    1. Typing advocate checklist fields as `list[str]` vs `str`, preserving `ASSET 01`'s `Type of judgment` and `Note to the judges`, typing `JudgeRole.hard_rules`, and typing `JudgeRuling.verdict: str` dynamically validated in Gate A.
    2. Stage-level vs per-role mapping in `config/models.json`, verifying the 4 OpenRouter slugs, and creating `.venv` with Python 3.12.9 (because default Miniconda Python 3.13.9 failed `pyexpat` DLL import).
    3. Adding `tests/test_assets.py` so `pytest -v` exits `0` in Turn 1, and renaming `master` to `main`.
- **Human / Architect Approvals & Adjustments:**
  - Approved all proposals with exact specifications:
    - Store advocate `values`, `key_evidence`, `must_admit`, `blind_spots`, `must_not` as `list[str]`.
    - Add optional `type_of_judgment` and `note_to_judges` to `ChargeSheet` and sync `SPEC.md` Section 2.
    - Capture `Your ruling` as `JudgeRole.ruling_instructions: str`, define `JudgeHardRules`, and keep `question_analysis` before `verdict: str` on `JudgeRuling`.
    - Structure `config/models.json` presets by stage (`advocate`, `judge`, `gate_b_auditor`) plus `role_overrides: {}`; confirmed all 4 OpenRouter slugs are verified.
    - Approved Python 3.12.9 `.venv`, branch `main`, ignoring `reference/` and `logs/*.log`, adding `tests/test_assets.py` with explicit assertions, checking `gh` CLI for public GitHub repo creation (without pushing), and establishing `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, and `docs/history/` (updating `AGENTS.md` Section 4 accordingly).
    - Hold commit and push until human/architect review of Turn 1 outputs.

## 4. Files Created / Modified
- **Created:**
  - `.gitignore`, `.env.example`, `pyproject.toml`, `logs/.gitkeep`
  - `AGENTS.md`, `SPEC.md`, `DESIGN_SPEC.md`, `docs/DECISIONS.md`
  - `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, `docs/history/2026-12-18_0132_turn-01_scaffold-and-assets.md`
  - `assets/cases/trb-js-001.json`
  - `assets/roles/advocates/jon_snow.v1.json`
  - `assets/roles/advocates/tyrion_lannister.v1.json`
  - `assets/roles/advocates/daenerys_targaryen.v1.json`
  - `assets/roles/advocates/grey_worm.v1.json`
  - `assets/roles/judges/judge_a_kant.v1.json`
  - `assets/roles/judges/judge_b_mill.v1.json`
  - `assets/roles/judges/judge_c_arendt.v1.json`
  - `config/models.json`
  - `src/__init__.py`, `src/core/__init__.py`, `src/core/schemas.py`
  - `src/scripts/__init__.py`, `src/scripts/validate_assets.py`
  - `tests/test_assets.py`
- **Modified (post-approval spec/governance syncs):**
  - `SPEC.md` (added optional `type_of_judgment` and `note_to_judges` in Section 2)
  - `AGENTS.md` (updated Section 4 to include mandatory `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, and `docs/history/` updates)
- **Local Untracked/Gitignored Artifacts:**
  - `.venv/` (Python 3.12.9 virtual environment), `reference/The Tribunal_ the Jon Snow case asset pack.docx`

## 5. Exact Verification Gate Outputs

### `mypy --strict src`
```text
Success: no issues found in 5 source files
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
collecting ... collected 8 items

tests/test_assets.py::test_validate_all_assets_succeeds PASSED           [ 12%]
tests/test_assets.py::test_canonical_case_facts_f1_to_f8 PASSED          [ 25%]
tests/test_assets.py::test_advocates_disable_blind_spot_injection_and_grey_worm_has_hindsight_guard PASSED [ 37%]
tests/test_assets.py::test_judges_and_arendt_banned_phrase PASSED        [ 50%]
tests/test_assets.py::test_models_config_presets_and_budget PASSED       [ 62%]
tests/test_assets.py::test_judge_ruling_field_order_puts_question_analysis_before_verdict PASSED [ 75%]
tests/test_assets.py::test_grounded_point_requires_guess_label_when_prediction_true PASSED [ 87%]
tests/test_assets.py::test_advocate_brief_requires_exactly_three_arguments PASSED [100%]

============================== 8 passed in 0.11s ==============================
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
- **GitHub Remote Pending:** `gh` CLI is not installed on this machine, so `origin` remote was not created automatically. Create the public `the-tribunal` repository on GitHub and attach `origin` manually before pushing Commit 1.
- **Workstation `pip.ini` Notice:** System/user `pip.ini` includes an unreachable `extra-index-url` (`https://pypi.ngc.nvidia.com`), causing pip retries unless `--retries 1 --timeout 3` or PyPI-only index settings are used.
- **Next Turn (Turn 2):** Implement `src/core/context_builder.py` (pure structural isolation builders), `src/core/gate_a.py` (deterministic schema/word-limit/fact-ID/regex validators), and unit tests (`tests/test_isolation.py`, `tests/test_gate_a.py`).
