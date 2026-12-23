# Turn 09 — Nemotron Presets on NVIDIA NIM and a Paid-Preset Gate

- **Timestamp:** 2026-12-23 00:25 IST
- **Branch:** `turn-9-nemotron-presets` (from `main` at `9d04239`)
- **Commit SHA:** `136aa8b` (merge `eeb4289`)
- **Status:** Reverted in Turn 10 by `fcae1e4`. The rest of this file is the original record, and it describes code that is no longer in the tree. See [Turn 10](2026-12-23_1545_turn-10_revert-nvidia-closeout.md) and `ADR-009`.

## 1. Functional completeness
- Three $0 presets call NVIDIA NIM directly: `nemotron_bolt`, `nemotron_lightning`, and `nemotron_super`. Models, timeouts, and reasoning settings follow the approved plan and are listed in `ADR-009`.
- `ALLOW_PAID_PRESETS=false` disables `economy`, `frontier_judges`, and `diverse_panel`. The API gives the reason, the selector shows it, and `POST /api/runs` returns HTTP 400.
- `free`, `economy`, `frontier_judges`, and `diverse_panel` are unchanged in `config/models.json`.
- **Not complete:** no live NVIDIA call has been made, so there is no speed or quality result yet.

## 2. Sound verification
- `ruff`, `mypy --strict src`, `validate_assets`, `node --check`, and `pre_commit_check`: passed. `pytest -v`: 300 passed, 0 warnings (39 new).
- 13 deliberate breakages in scratch copies were all caught by the new tests. They cover parameter leaks to the fallback, wrong keys, extra fields, cost, both gates, and redaction.
- The page was opened in a browser with `ALLOW_PAID_PRESETS=false` and no NVIDIA key. Six presets were disabled with their reasons, Gate B started off on every free preset, and direct requests returned HTTP 400 without creating a run.
- Model IDs were checked against NVIDIA's public model list, and parameters against its hosted API reference.
- **Not tested:** a live NVIDIA call, and the new variables on Railway.

## 3. Engineering hygiene
- One client still sends every call. Provider differences sit in one request builder, and the ledger, 429 waits, empty-reply retry, and fallback code are shared.
- The config schema refuses reasoning options that the target model could not use.
- Two existing assertions named the old preset list and the old Gate B rule. They now expect the new ones, and none was removed.

## 4. Rationale & communication
- **Lightning risk:** Ultra and Nano Omni were excluded because their hosted references list no structured output. Lightning's reference has the same gap. It was kept as requested, and the risk is recorded in `ADR-009`.
- **Added beyond the plan:** the retry endpoint is gated too, `nvapi-` keys are redacted and blocked from commits, NVIDIA requests omit `usage` and keep `temperature` above 0, and both command-line tools check the right key. Without these, the change would have leaked keys, spent money on a free-only site, or sent fields NVIDIA does not list.
- **`json_schema`:** the client used `json_object` before this turn, not `json_schema`. NVIDIA requests now use `json_schema`, and OpenRouter requests are unchanged.

## 5. Full auditability
- **Updated:** `.env.example`, `README.md`, `CHANGELOG.md`, `docs/DECISIONS.md` (`ADR-009`), `docs/AUDIT_TRAIL.md`, `docs/ROADMAP.md`, `docs/LESSONS_LEARNED.md`. Turn 8 follow-up backfilled as `d2aea2c` (merge `9d04239`).
- **Left as is:** `SPEC.md` does not mention the new presets, the gate, or NVIDIA calls, because changing it needs explicit approval. `AGENTS.md` still names OpenRouter as the only provider.
- **Open risks:** the Lightning question above, and NVIDIA's rate limits under seven parallel agents, which have not been measured.
