# Turn 13 — Two Versions: One LLM vs. Seven LLMs

- **Timestamp:** 2026-12-23 23:48 IST
- **Branch:** `turn-13-two-versions-v1-v2` (from `main` at `23eb8e5`)
- **Commit SHA:** `2ea4ae4` (merge `6c84cfc`), tag `v1.1.0`

## 1. Functional completeness
- **Version 1 (`economy`):** `deepseek/deepseek-v4.1-flash-1214` plays all 7 participants, and it is also their fallback.
- **Version 2 (`diverse_panel`):** 7 primaries and 7 fallbacks, 14 different models, none shared with the auditor.
- **Only the models differ.** Prompts, sequence, output formats, limits, timeouts, effort, the Gate B auditor, UI, and ledger are the same.
- **UI:** new labels in the preset picker, and a neutral pill (`Version 1 · 1 LLM` or `Version 2 · 7 LLMs`) under the picker, in the run header, and as text in Past Runs. Preset IDs are unchanged.
- **Asset pack check:** all text in the case file and the 7 profiles was compared with the updated `.docx` by script. Every sentence matches word for word. The only extra strings are IDs, version numbers, the `Note:` prefix on one evidence rule, and the repository's own `hindsight_guard_note`.
- **Not complete:** `frontier_judges` still has no run with all three rulings. It is not one of the two versions.

## 2. Sound verification
- `ruff check src tests`: All checks passed! `mypy --strict src`: no issues in 27 files. `validate_assets`: 9 of 9. `node --check`: passed. `pre_commit_check`: passed.
- `pytest -v`: 299 passed, 0 warnings. The files ran as separate parallel processes to save time, and the total was counted across all of them.
- **New tests:** one LLM in Version 1 with fallbacks included; 14 different models in Version 2; identical request bodies apart from `model`; `validate_assets` rejects six kinds of broken config; UI labels and counts match the config.
- **Browser:** local server with the production CSP. Setup, a Version 1 run, a Version 2 run, a failed Version 2 run, and Past Runs: 0 CSP violations, no console messages.
- **Paid runs, local, Gate B on:** Version 1 `3c4880f4-551c-4bc3-890b-40b3da828955` ($0.0115), Version 2 `a36b0673-85d5-42a0-8f89-fb2615317243` ($0.0377) and `6fdbc67d-b375-4e1a-9004-6285ab8c55bd` ($0.0414). All `COMPLETED`, 7 of 7 on the first try.
- **Order bias:** no verdict changed in 6 pairs per version.

## 3. Engineering hygiene
- The six core invariants are unchanged. Every paid call, probes included, went through `src/core/openrouter.py` and has a ledger row.
- **Spend:** 109 calls, $0.3028 in the ledger. OpenRouter's meter rose by $0.2915.
- **Secrets:** `git log --all -p -S "sk-or-"` and `-S "nvapi-"` show only bare prefixes and test fixtures. The real key from `.env` appears in no commit, and no `.env` file was ever committed.
- **Existing tests changed:** four assertions named `economy` as a preset without limits of its own. That is no longer true. The checks of client defaults now use `frontier_judges`, and `economy` is checked against its new values. No check was removed.

## 4. Rationale & communication
- **Why the old lineup failed:** MiniMax broke the schema once and the 120-word limit twice. Qwen 3.8 Flash ran out of its 4,096 tokens and then timed out at 45 s. In the new probes it needed 46 to 48 s, so its limit was simply too short.
- **Difference from the request, `free`:** the request described `free` as single-LLM. It is not: live run `071ca803-6e8f-413d-8182-1203b147c360` was answered by two different Nemotron models. Labelling it Version 1 would be wrong, so its description says it is neither version.
- **Addition to the request, Version 1 fallback:** the old fallback was a second DeepSeek model, so one timeout could have broken the "same LLM" rule. The cost is that Version 1 now fails loudly if that model is down everywhere.
- **Why `economy` limits changed:** equal limits are the only way to keep the models as the single difference. Version 1 was measured again for that reason.
- **App version:** raised to `1.1.0` to match the planned tag.

## 5. Full auditability
- **Updated:** `config/models.json`, `src/scripts/validate_assets.py`, `src/static/app.js`, `src/static/index.html`, `src/api/app.py`, `pyproject.toml`, four test files, `SPEC.md` and `DESIGN_SPEC.md` (owner approved), `AGENTS.md`, `README.md`, `CHANGELOG.md`, `docs/BENCHMARK.md`, `docs/COORDINATION_DESIGN.md`, `docs/DECISIONS.md` (`ADR-011`), `docs/LESSONS_LEARNED.md` (32 to 35), `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`, and eight reports in `docs/benchmarks/`.
- **`AGENTS.md` / `CLAUDE.md`:** `AGENTS.md` (44 lines) gains the two-versions rule and the missing `node --check` gate. `CLAUDE.md` still only imports it, so nothing is duplicated.
- **Lineup probe:** run with a throwaway script that called the app's own client. Its results are in `docs/benchmarks/2026-12-23_2335_lineup-probe.json`; the script is not in the repository.

## Addendum — Live Version 2 on Railway (2026-12-24 00:41 IST, branch `docs/turn-13-live-check`)

| Run ID | Purpose | Result | Ledger rows | Cost |
| --- | --- | --- | --- | --- |
| `733a623b-92f7-41c6-a97d-abd6a6685f6b` | Clean Version 2 run, Gate B on | `COMPLETED`, 7 of 7 on the first try, 7 LLMs. Audits: 2 clean, 5 flagged | 15 | $0.0428 |
| `59fdbd00-6a8b-488e-b8be-b441984950be` | First live attempt, recovered | `FAILED_STAGE_1`, then `PARTIAL_FAILURE`, then `COMPLETED`. Audits: 1 clean, 6 flagged | 31 | $0.0478 |
| `21b5125b-cf80-4057-a09b-ae525c8cbd5f` | Second live attempt, recovered | `FAILED_STAGE_1`, then `COMPLETED`. Audits: 1 clean, 6 flagged | 15 | $0.0430 |

- **Rulings in all three runs:** Judge A `NOT JUSTIFIED`, Judge B `JUSTIFIED`, Judge C `NOT JUSTIFIED`.
- **Why the first two stopped:** the live OpenRouter key was almost out of credit. OpenRouter refused 13 calls with HTTP 402 (12 on the first run, 1 on the second), at no cost. No model failed.
- **Mistake made here:** the second run was started before one call had proved that the new key was active. It was not: the key had been set on a second Railway project that runs the same code with another database. Lesson 36 comes from this.
- **Clean run:** its only error row is one empty reply from the Gate B auditor at 6,144 tokens, which recovered automatically.
- **Not used as evidence:** run `4c6bdb63-d79a-467a-9df6-e66532572439` completed on that second project. It is not on the submitted site.
- **Spend:** $0.1336 on the live site for these three runs. Turn 13 local spend is $0.3140, including one $0.0112 call that checked the local key.
