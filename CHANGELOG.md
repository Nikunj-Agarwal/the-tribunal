# Changelog

All notable changes to **The Tribunal** are documented in this file using [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) conventions. Timestamps are recorded in IST (`UTC+05:30`).

## [Unreleased]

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
