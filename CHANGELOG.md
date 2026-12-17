# Changelog

All notable changes to **The Tribunal** are documented in this file using [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) conventions. Timestamps are recorded in IST (`UTC+05:30`).

## [Unreleased]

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
