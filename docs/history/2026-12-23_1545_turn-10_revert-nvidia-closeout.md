# Turn 10 — Revert the NVIDIA Presets and Close Out

- **Timestamp:** 2026-12-23 15:45 IST
- **Branch:** `turn-10-revert-nvidia-closeout` (from `main` at `eeb4289`)
- **Commit SHA:** Revert `fcae1e4`, then the merge commit of `turn-10-revert-nvidia-closeout`

## 1. Functional completeness
- Turn 9 is reverted. The app has four presets (`free`, `economy`, `frontier_judges`, `diverse_panel`), and all of them use OpenRouter.
- The docs match the reverted code, the live stack (Railway and Neon), and the 261-test suite.
- The fresh-clone setup check left open in Turn 8 is done.
- **Not complete:** on the live site, a custom charge sheet and a simulated Judge B failure have not been checked. The paid presets, order bias, and live Gate B audits are not measured. There is no final Git tag.

## 2. Sound verification
- `git diff 9d04239..HEAD` was empty right after the revert, and both commits have the same tree hash (`94b3429`).
- `ruff`, `mypy --strict src`, `validate_assets`, `node --check`, and `pre_commit_check`: passed. `pytest -v`: 261 passed, 0 warnings.
- **Fresh clone** of `fcae1e4` in a temporary folder, with a new Python 3.12.9 environment: `pip install -e ".[dev]"` succeeded, 261 tests passed with 0 warnings, and 9 of 9 assets passed. The tests ran as three parallel groups (50 + 71 + 140). The clone was deleted afterwards.
- **Live site, read through its public API:** run `071ca803-6e8f-413d-8182-1203b147c360` is `COMPLETED` with 7 of 7 agents passed, Gate B off, 48 ledger rows, and $0. Its Human Judgment was still there after the Turn 9 deploy.
- **Not tested:** any new live model call.

## 3. Engineering hygiene
- `git revert -m 1` kept the full history. Nothing was rebased or force-pushed.
- No code was edited by hand in this turn. Every change after the revert is in documentation.
- The fresh install found a wrong tip in `README.md`: `PIP_CONFIG_FILE=NUL` does not skip a dead pip mirror, because pip checks for lowercase `nul`. The tip and lesson 1 are fixed.

## 4. Rationale & communication
- `SPEC.md` is written for OpenRouter alone. Removing the second provider brings the code back in line with it before submission (`ADR-009`).
- **Unverified claim:** the project owner reports testing the NVIDIA presets live with Gate B. No run ID, ledger row, or report from that test was found in the repository, the local database, or the live site, so `ADR-009` attributes the statement and gives no result.
- **Paid presets are open again:** `ALLOW_PAID_PRESETS` is gone, so any visitor can start a paid run if the live key has credits. The $0.15 run, $1.00 daily, and $4.00 lifetime caps still apply.

## 5. Full auditability
- **Updated:** `README.md`, `SPEC.md`, `CHANGELOG.md`, `docs/AUDIT_TRAIL.md`, `docs/BENCHMARK.md`, `docs/DECISIONS.md` (`ADR-009`), `docs/LESSONS_LEARNED.md`, `docs/ROADMAP.md`. Backfilled the Turn 8 follow-up (`d2aea2c`, merge `9d04239`) and Turn 9 (`136aa8b`, merge `eeb4289`).
- **Checked, no change needed:** `AGENTS.md` and `.env.example`.
- **`SPEC.md`:** one phrase changed. Per-model fallback prices were "planned for Turn 7" and are now "not implemented". No invariant changed.
- **Restored after the revert:** the Turn 9 history file, change log entry, and lesson 25. Their original text is kept, apart from the reverted status and SHAs.
- **Open risks:** the real proxy hop count on Railway is not measured, and the free tier often refuses requests.
