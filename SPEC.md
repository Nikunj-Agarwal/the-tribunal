# SPEC.md — The Tribunal (v1.0)

## 1. Core Purpose
A user submits a structured Charge Sheet (with Case `TRB-JS-001` preloaded as a one-click canonical case). The system runs 4 isolated Advocates, validates their briefs, runs 3 isolated Judges on the Charge Sheet plus all 4 verified briefs, validates their rulings, and presents the 3 verdicts side by side without ever combining them.

## 1.5 Problem Framing, Architectural Fixed Points & Security Bounds
- **Stated User Model:** A thoughtful decision-maker weighing a hard moral/political judgment who must read all 3 independent rulings—not a reader seeking a 1-word recommendation or majority count.
- **Stakeholders:** The decision-maker (user), the subject being judged, and the operator controlling API spend.
- **Explicit Out-of-Scope:** Combined verdicts, majority votes/counts, recommendations, real-world criminal statutes, and novel-only canon.
- **Architectural Fixed Points:**
  - (a) Every LLM call flows exclusively through `src/core/openrouter.py`.
  - (b) One home for each fact (search existing tables before creating any new store).
  - (c) `ledger_entries` is strictly append-only (no update or delete helpers).
  - (d) Every run exposes two explicit side-by-side artifacts: **Protocol** (3 unmerged rulings + 4 briefs with explicit `side`) and **Budget** (per-agent tokens, cost, and latency distribution: `min`/`median`/`p95`/`max`—never a lone mean).
- **Security & 4 Prompt-Injection Bounds (Module 17):**
  1. **Mark untrusted input as data:** Fence `<charge_sheet>` and `<brief>` payloads in XML tags with `\u003c`/`\u003e` escaping so embedded instructions cannot break out of data blocks.
  2. **Limit what models can do:** Grant zero tools to Advocates and Judges—pure text-to-JSON generation only.
  3. **Place deterministic & semantic checks at high-impact boundaries:** Enforce Gate A deterministic validators, optional isolated Gate B semantic auditing, and Human Final Judgment.
  4. **Block model output from triggering consequential actions without validation:** Never launch Stage 2 without clearing the Stage 1 Gate A barrier; render model text with strict `textContent`/escaping in the UI against XSS; use parameterized SQLAlchemy ORM queries only against SQLi.
- **Known Pitfalls Guarded Against:** Ledger double-counting on retries, judge-to-judge leakage, hindsight leaks, silent failure blanks, mean-latency distortion, and implementation-confirming tests.

## 1.6 Two Versions (Asset Pack Requirement)
The updated asset pack asks for the Tribunal in two versions, in the same repository and the same deployed app.

| | Version 1 | Version 2 |
| --- | --- | --- |
| Rule | The same LLM plays all 7 participants | Each of the 7 participants is played by a different LLM |
| Preset ID | `economy` | `diverse_panel` |
| Label | `Version 1 — Same LLM for all 7 participants` | `Version 2 — 7 Different LLMs, 1 per participant` |
| Run header cue | `Version 1 · 1 LLM` | `Version 2 · 7 LLMs` |

- **Participants** are the 4 advocates and 3 judges. The Gate B auditor is not a participant. Both versions use the same auditor, `deepseek/deepseek-v4.1-flash-1214`.
- **Fallbacks count too:** Version 1 falls back to its own model, so a second LLM never joins. In Version 2 no primary or fallback is shared between two participants, or with the auditor.
- **Only the models differ.** The charge sheet, profiles, sequence, output formats, isolation, gates, retries, token limits, timeouts, reasoning effort, UI, and ledger are identical. `src/scripts/validate_assets.py` rejects a config that breaks any of these rules.
- **`free` and `frontier_judges` are neither version.** `free` gives all participants one setting, but `openrouter/free` is a router that picks a model per call, so several LLMs can answer in one run.

Version 2 lineup, checked live on 2026-12-23 (`docs/BENCHMARK.md`):

| Participant | Primary | Fallback |
| --- | --- | --- |
| `jon_snow` | `mistralai/mistral-5-flash` | `mistralai/mistral-5-nano` |
| `tyrion_lannister` | `qwen/qwen4-35b-a3b` | `nvidia/nemotron-3-super-120b-a12b` |
| `daenerys_targaryen` | `z-ai/glm-5.3` | `z-ai/glm-5.3-flash` |
| `grey_worm` | `x-ai/grok-4.3` | `upstage/solar-mini-4-5` |
| `judge_a_kant` | `openai/gpt-6.1-terra` | `openai/gpt-6-luna` |
| `judge_b_mill` | `google/gemini-3.8-flash` | `google/gemini-3.7-flash` |
| `judge_c_arendt` | `anthropic/claude-haiku-5.5` | `anthropic/claude-haiku-4.5` |

`config/models.json` is the authoritative copy of this table.

## 2. Input Contract: Charge Sheet Schema
A valid Charge Sheet JSON object must contain:
- `case_id` (non-empty string, e.g., `"TRB-JS-001"`)
- `title` (string)
- `source_scope` (string, e.g., `"HBO TV series Game of Thrones, up to and including S8E6"`)
- `defendant` (string)
- `deceased_or_subject` (string)
- `act` (string)
- `question` (string)
- `allowed_verdicts` (list of 2–10 distinct labels; each a single line of 1–64 characters from `A-Z a-z 0-9 space _ - /`; defaults to `["JUSTIFIED", "NOT JUSTIFIED"]`)
- `type_of_judgment` (optional string or null, e.g., moral/political framing from the asset pack)
- `agreed_facts` (list of >= 2 objects: `{ "id": "F1", "text": "..." }`)
- `open_questions` (list of `{ "topic": "...", "question": "..." }`)
- `note_to_judges` (optional string or null, e.g., charge-sheet boundary note to the judges)
- `evidence_rules` (list of strings)
- `disallowed_sources` (list of strings)

**Size limits:** `case_id` <= 128 characters, `title` <= 200, `act` <= 500, at most 25 `agreed_facts` with `text` <= 1000 (remaining limits live in `src/core/schemas.py`). Request bodies over 64 KB on `/api/*` return HTTP `413`.

## 3. Runtime Execution Topology
### Stage 1: Advocates (Parallel Fan-Out)
- Agents: `jon_snow` (defense), `tyrion_lannister` (defense), `daenerys_targaryen` (prosecution), `grey_worm` (prosecution).
- Permitted input: `charge_sheet` + that advocate's own versioned role file (`assets/roles/advocates/<id>.v1.json`) ONLY.
- Concurrency: Run all 4 concurrently via `asyncio.gather(..., return_exceptions=True)`.
- Timeout: 45s per call by default. A preset may override any stage's timeout with an optional `timeout_s` in `config/models.json`; `free` sets 75s for advocates and judges, Version 1 and Version 2 both set 60s for advocates and 75s for judges, `frontier_judges` keeps the defaults, and every preset sets 60s for Gate B. Versions 1 and 2 also share `reasoning_effort: "low"` and output limits of 6144 tokens (advocates) and 8192 (judges); the other presets give advocates 4096. Max retries on schema/Gate A failure: 2 (each retry receives only the exact failed rule message).
- **Stage 1 Barrier Rule:** Stage 2 starts ONLY if all 4 advocates reach `status = "PASSED"`. If >= 1 advocate ends in `status = "FAILED"`, the run stops with `run_status = "FAILED_STAGE_1"`, persists all completed + failed cards, and exposes `POST /api/runs/{run_id}/retry/{role_id}`.

### Stage 2: Judges (Parallel Fan-Out)
- Agents: `judge_a_kant`, `judge_b_mill`, `judge_c_arendt`.
- Permitted input: `charge_sheet` + all 4 verified `AdvocateBrief` objects (wrapped in XML tags `<brief advocate="..." side="...">`) + that judge's own versioned role file (`assets/roles/judges/<id>.v1.json`) ONLY.
- Zero peer leakage: No judge payload may contain any other judge's role text, deliberation, or ruling.
- Concurrency: Run all 3 concurrently. Timeout: 60s per call by default (75s on `free`, Version 1, and Version 2). Max retries: 2.
- **Stage 2 Partial Failure Rule:** Because judges are independent, if 1 judge ends in `FAILED` while peers succeed, set `run_status = "PARTIAL_FAILURE"`. Persist and display the succeeded verdicts alongside a loud `FAILED` card for the failed judge, with a per-judge retry action.
- **Gate B Audits:** When Gate B is on, audits start only after every judge in the current Stage 2 pass has settled, so they never compete with those judges for budget or rate limits. Two limits are known. Audit spend counts toward the run cap, so a later judge retry in the same run can be refused with `BUDGET_EXCEEDED`. Concurrent runs share the daily and lifetime caps, so one run's audits can cause another run's agents to be refused. The run shows `RUNNING_GATE_B` until they finish, then takes the status its agents already earned. `FAILED_STAGE_1` runs no audits until a retry clears Stage 1.
- **Budget Failure Precedence:** If any agent in either stage fails with `BUDGET_EXCEEDED`, set `run_status = "BUDGET_EXCEEDED"` instead of `FAILED_STAGE_1` or `PARTIAL_FAILURE`. Rulings and briefs that already passed stay readable.

### Interrupted Runs & Deployment
- A run cut off by shutdown or a crash is finalized as `FAILED_STAGE_1` (Stage 1 incomplete) or `PARTIAL_FAILURE`, or as `BUDGET_EXCEEDED` if an agent had already failed with that code, with its unfinished agents `FAILED` (`error_code = "INTERRUPTED"`) and retryable. Judges that never started stay `QUEUED` behind the Stage 1 barrier. If only Gate B audits were unfinished, those audits are recorded as `INTERRUPTED` and the run keeps the status its agents earned. Startup applies the same rule to runs left behind by a hard crash.
- Active tasks, SSE subscribers, budget reservations, and rate limits live in process memory, so deploy exactly one worker: `uvicorn src.api.app:app --workers 1 --timeout-graceful-shutdown 10`. The graceful timeout matters because open SSE streams would otherwise hold up shutdown.

## 4. Required Output Schemas & Gate A (Deterministic Code Validators)
### AdvocateBrief Schema & Gate A Rules
- `position`: string, **exactly 1 sentence** stating whether the act was justified and why.
- `arguments`: list of **exactly 3** `GroundedPoint` objects (`claim`, `fact_ids` containing >= 1 valid `F#` from the submitted Charge Sheet, `contains_prediction: bool`, `guess_label: str | null` required whenever `contains_prediction` is true).
- `strongest_point_against`: non-empty string.
- `rebuttal_to_strongest_point`: non-empty string.
- `doubt`: non-empty string naming one unclear fact or "what if".
- `closing`: string, **<= 120 words** (`len(closing.split()) <= 120`).

### JudgeRuling Schema & Gate A Rules
- `question_analysis`: list answering each mandatory question from the judge's profile (generated *before* the verdict to force structured deliberation).
- `verdict`: **strictly** one of the 2–10 labels in `charge_sheet.allowed_verdicts` (`"JUSTIFIED"` or `"NOT JUSTIFIED"` for `TRB-JS-001`), nothing else.
- `main_principle`: non-empty string naming the governing principle from the judge's profile.
- `reasons`: list of **>= 2** `GroundedPoint` objects citing valid `F#` IDs from the Charge Sheet.
- `strongest_objection`: non-empty string.
- `response_to_objection`: non-empty string.
- `doubt`: non-empty string naming the single assumption most likely to flip the verdict.
- **Hard Content Rules (Gate A):**
  1. `judge_c_arendt`: Case-insensitive regex reject `\bbanality\s+of\s+evil\b`.
  2. `judge_b_mill`: Reject fabricated numeric percentages or invented death counts (e.g., `\b\d{1,3}%\b` or `\b\d{3,}\s+(lives|deaths|people)\b`) where qualitative likelihoods are required.
  3. All Judges: Regex reject historical thinker impersonation (`\b(as kant|as mill|as arendt|kant would decide|mill would rule|arendt's own verdict)\b`, case-insensitive).
  4. All Agents (when `case_id == "TRB-JS-001"`): Reject obvious post-stabbing hindsight terms (`"bran becomes king"`, `"bran the broken"`, `"drogon melts"`, `"melted the iron throne"`, `"exiled to the night's watch"`) and book-only entities (`"lady stoneheart"`, `"young griff"`, `"faegon"`).

## 5. Gate B (Optional Isolated Semantic Auditor)
- Toggleable per run (default: ON for canonical runs, configurable in UI).
- Uses one isolated call per output that passed Gate A, to the preset's `gate_b_auditor` in `config/models.json`.
- Permitted input: the Charge Sheet, that one output, and that role's own criteria from its asset file. The auditor never receives peer outputs, the agent's prompt or retry history, `blind_spots`, or the agent's model name.
- Answers six binary checks per output: `fact_citation_fidelity`, `must_admit_present`, `must_not_respected`, `fair_opposition` (no strawman), `no_hindsight`, and `guesses_labeled`. For judges, the two role checks use the mandatory questions, framework, limits, and hard rules. Code computes the overall result from the six answers.
- The result is stored as `gate_b_result` on that output and shown on its card as passed, flagged, or failed. A flag or a failed audit never changes a brief, a ruling, or the run status.
- A failed audit (timeout, HTTP error, unusable reply, budget cap) is stored with `passed = false`, an `error_code`, and a redacted `error_message`. Audits have no repair loop; provider fallback and 429 waits still apply.
- **Token and time budget:** Every preset sets `max_tokens: 6144` and `timeout_s: 60` for `gate_b_auditor`, with `reasoning_effort: "low"`. OpenRouter counts hidden reasoning and the visible reply against the same `max_tokens`. `reasoning_effort` and `reasoning_max_tokens` are mutually exclusive: config loading rejects a role that sets both, and a request carries at most one. When a reply is empty, or an audit reply is unusable, the stored error names the provider's `finish_reason`; `length` means the token budget ran out.
- **Retry Audit:** An audit that failed to execute (it has an `error_code`, so the output is unaudited) can be repeated once the run has finished. The retry sends only that output to the auditor. The run shows `RUNNING_GATE_B` meanwhile, then returns to the status and message it had before.
- **No auditor shopping:** An audit that finished, whether passed or flagged, is final. Trying to repeat it returns `400`, including when it came from a retry. A judge retry audits only outputs with no stored audit result, and retrying a `PASSED` agent returns `409`.
- **Status indicator:** The run header shows one Gate B status: `OFF`, waiting, `auditing X/Y`, not run, or separate counts of clean, flagged, and unaudited outputs. Past Runs marks runs that had Gate B on. Neither shows a score or a merged verdict.
- Known limit: judge audits do not include the briefs, so they cannot check whether a judge misquoted an advocate.

## 6. Financial Management & Abuse Protection
- Gate B calls are logged under `role_id = "<role_id>:gate_b"`, so agent totals exclude audit cost and run totals include it.
- Every OpenRouter call logs exact `usage.cost` (from OpenRouter Usage Accounting) into `ledger_entries`.
- When a paid model omits `usage.cost`, the ledger records a token-based estimate at flat rates ($1.00 / 1M input + $3.00 / 1M output, minimum $0.0001) and logs a warning. Some configured models charge more than these rates, so the estimate can be too low; per-model rates are not implemented. `:free` models and `openrouter/free` record `0.0`.
- Default preset: `"free"` (zero-cost OpenRouter `:free` models, see ADR-006); `"economy"` (Version 1), `"diverse_panel"` (Version 2, 7 vendors, ADR-008 and ADR-011), and `"frontier_judges"` are paid.
- Each paid call reserves $0.02 (`paid_call_reservation_usd`) against every cap until its ledger row commits (Gate B audits reserve $0.005, `gate_b_call_reservation_usd`), so parallel agents cannot all pass the same check. A call that costs more than its reservation can still overshoot a cap by the difference.
- Hard ceilings in `config/models.json`:
  - `max_run_cost_usd`: `0.15`
  - `daily_system_cap_usd`: `1.00`
  - `lifetime_system_cap_usd`: `4.00`
- Thresholds: `>= 80%` yellow alert in UI; `>= 100%` blocks new runs and retries on every preset, including `free`, with loud `BUDGET_EXCEEDED` error while keeping past runs browsable.
- Rate limit: Max `10` new runs and `20` retries (agent and audit retries together) per IP per hour on public deployment. Behind proxies the client IP is read from the right of `X-Forwarded-For` using `TRUSTED_PROXY_HOPS`.
- Testing hook: A clearly labeled `"Failure-mode test"` dropdown in the UI (and `simulate_failure_role` optional API field) forces a controlled failure of any one of the 7 roles so any reviewer can verify loud failure handling and single-agent retry without breaking API keys.

## 7. API Endpoints
- `GET /` — Serves the Tribunal web UI.
- `GET /health` — Liveness check for the host. Returns `{"status": "ok"}`, reads no database, and calls no model.
- `GET /api/cases/canonical` — Returns `TRB-JS-001`.
- `GET /api/models` — Returns active presets & budget status from `config/models.json` + ledger totals.
- `GET /api/runs` — Lists past runs (newest first), each with `gate_b_enabled`.
- `POST /api/runs` — Validates Charge Sheet, checks rate limit & budget, creates run, starts async background execution, returns `{ "run_id": "...", "status": "QUEUED" }`.
- `GET /api/runs/{run_id}` — Returns full run state (Charge Sheet, 4 advocate cards, 3 judge cards, Gate A/B reports, ledger entries, human verdict).
- `GET /api/runs/{run_id}/stream` — Server-Sent Events (SSE) stream pushing live state transitions (`QUEUED`, `RUNNING`, `VALIDATING`, `RETRYING`, `PASSED`, `FAILED`), run status changes, and one `gate_b_result` event per finished audit.
- `POST /api/runs/{run_id}/retry/{role_id}` — Retries a single failed advocate (and unlocks Stage 2 if all 4 pass) or a single failed judge. Also accepts an agent left unfinished once the run is terminal. Returns `429` when rate limited and `402` when a system cap is spent.
- `POST /api/runs/{run_id}/retry-audit/{role_id}` — Repeats one Gate B audit that failed to execute (see Section 5). Returns `400` if that audit already finished, `409` if the run is still active or the output has no failed audit, `404` for an unknown run or role, `429` when rate limited, and `402` when the run, daily, or lifetime cap is spent. Every request sent adds its own ledger row, and earlier rows stay.
- `POST /api/runs/{run_id}/human-judgment` — Saves the human user's own verdict and rationale for that run. Returns `409` unless the run is `COMPLETED`, `PARTIAL_FAILURE`, or `BUDGET_EXCEEDED`.
