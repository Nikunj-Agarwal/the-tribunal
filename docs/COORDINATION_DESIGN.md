# Multi-Agent Coordination Design — The Tribunal

Pre-orchestration design written prior to Turn 4 (`src/core/orchestrator.py` and FastAPI routes). Defines the workflow topology, context isolation boundaries, typed handoffs, failure dispatch rules, and expected cost/latency trade-offs.

---

## 1. Workflow Patterns & Where Used

| Pattern | Where Used in The Tribunal | Purpose |
| --- | --- | --- |
| **Parallelization (Fan-Out)** | Stage 1 (4 Advocates concurrently) and Stage 2 (3 Judges concurrently) via `asyncio.gather(..., return_exceptions=True)` | Runs independent roles simultaneously so wall-clock latency reflects the slowest peer per stage rather than the sum of 7 sequential calls. |
| **Barrier / Prompt Chaining** | Stage 1 Advocates → **Gate A Barrier** → Stage 2 Judges | Guarantees judges deliberate only when all 4 advocate briefs exist and pass deterministic validation (`_validate_judge_brief_inputs` enforces the exact 4-brief set). |
| **Evaluator-Optimizer** | Bounded Gate A retry loop (`max_retries=2`, violation-only feedback) + optional isolated Gate B semantic auditor | Repairs format/grounding slips deterministically without leaking invalid assistant drafts; Gate B attaches non-blocking semantic audit reports (`must_admit`, `must_not`, subtle hindsight, guess labeling). |
| **Build-Time Peer Critic Separation** | Separate read-only Critic/Verifier audit passes before merging build turns (e.g., Turn 3 audit and Turn 6 whole-codebase decay audit) | Separates implementation from verification so defects, invariant leaks, and dead code are caught by an independent check before merge to `main`. |

---

## 2. Agent Roles & Sealed Context Boundaries

Structural isolation is enforced by **Python function signatures** in `src/core/context_builder.py`—never by prompt wording alone. Every fenced payload (`<charge_sheet>`, `<brief>`) escapes `<` and `>` as `\u003c` / `\u003e` to neutralize XML fence breakout attempts while staying valid RFC 8259 JSON. Each run emits auditable `IsolationProof` records (`build_advocate_isolation_proof`, `build_judge_isolation_proof`) listing exact `top_level_input_keys`, `included_brief_ids`, `excluded_peer_roles`, and canonical SHA-256 hashes.

| Role | Stage / Builder | Inputs Permitted | Explicitly Withheld |
| --- | --- | --- | --- |
| `jon_snow` (defense) | Stage 1 — `build_advocate_messages(charge_sheet, role)` | `charge_sheet`, own `jon_snow.v1.json` role profile | All 3 peer advocate briefs/roles, all judge profiles/rulings, own `blind_spots` (`inject_blind_spots_into_prompt = false`) |
| `tyrion_lannister` (defense) | Stage 1 — `build_advocate_messages(charge_sheet, role)` | `charge_sheet`, own `tyrion_lannister.v1.json` role profile | All 3 peer advocate briefs/roles, all judge profiles/rulings, own `blind_spots` (`inject_blind_spots_into_prompt = false`) |
| `daenerys_targaryen` (prosecution) | Stage 1 — `build_advocate_messages(charge_sheet, role)` | `charge_sheet`, own `daenerys_targaryen.v1.json` role profile | All 3 peer advocate briefs/roles, all judge profiles/rulings, own `blind_spots` (`inject_blind_spots_into_prompt = false`) |
| `grey_worm` (prosecution) | Stage 1 — `build_advocate_messages(charge_sheet, role)` | `charge_sheet`, own `grey_worm.v1.json` role profile (incl. `hindsight_guard_note`) | All 3 peer advocate briefs/roles, all judge profiles/rulings, own `blind_spots` (`inject_blind_spots_into_prompt = false`) |
| `judge_a_kant` | Stage 2 — `build_judge_messages(charge_sheet, advocate_briefs, role, brief_order)` | `charge_sheet`, all 4 Gate-A-verified `AdvocateBrief` objects (XML-fenced with `advocate` and `side`), own `judge_a_kant.v1.json` role profile | `judge_b_mill` and `judge_c_arendt` profiles, deliberations, and rulings; advocate `blind_spots`; internal retry traces |
| `judge_b_mill` | Stage 2 — `build_judge_messages(charge_sheet, advocate_briefs, role, brief_order)` | `charge_sheet`, all 4 Gate-A-verified `AdvocateBrief` objects (XML-fenced with `advocate` and `side`), own `judge_b_mill.v1.json` role profile | `judge_a_kant` and `judge_c_arendt` profiles, deliberations, and rulings; advocate `blind_spots`; internal retry traces |
| `judge_c_arendt` | Stage 2 — `build_judge_messages(charge_sheet, advocate_briefs, role, brief_order)` | `charge_sheet`, all 4 Gate-A-verified `AdvocateBrief` objects (XML-fenced with `advocate` and `side`), own `judge_c_arendt.v1.json` role profile | `judge_a_kant` and `judge_b_mill` profiles, deliberations, and rulings; advocate `blind_spots`; internal retry traces |
| Gate B Auditor (optional) | Post-Gate-A — `src/core/gate_b.py` (Turn 6) | Single target output (`AdvocateBrief` or `JudgeRuling`), `charge_sheet` facts/scope, that role's explicit checklist (`must_admit`, `must_not`, hindsight/guess rules) | Agent system prompts, chain-of-thought/retry history, model identity, peer judges' rulings, and other agents' audit reports |

---

## 3. Data Contracts & Progress Watching

- **Typed Pydantic JSON Handoffs (No Prose Re-Parsing):**
  - Input: `ChargeSheet` (`assets/cases/` or custom submission).
  - Stage 1 output: `AdvocateBrief` validated by `parse_and_validate_advocate` → `GateAResult`.
  - Stage 2 input: `Mapping[str, AdvocateBrief]` containing all 4 exact keys, serialized directly to fenced JSON—never flattened into freeform prose and re-parsed.
  - Stage 2 output: `JudgeRuling` (`question_analysis` strictly preceding `verdict`) validated by `parse_and_validate_judge` → `GateAResult`.
  - Client/Audit result: `AgentCallResult` records status, parsed model, violations, `IsolationProof`, latency, tokens, and exact `usage.cost`.
  - Optional Gate B (Turn 6): structured `audit_report` attached per output (non-blocking warning badge).
- **Persisted Database State Transitions (`src/db/`):**
  - `cases`: deduplicated `ChargeSheet` payloads keyed by canonical SHA-256.
  - `runs`: lifecycle status (`QUEUED`, `RUNNING_STAGE_1`, `FAILED_STAGE_1`, `RUNNING_STAGE_2`, `COMPLETED`, `PARTIAL_FAILURE`, `BUDGET_EXCEEDED`) and synced `total_cost_usd`.
  - `agent_outputs`: one row per `(run_id, role_id)` storing status, structured payload JSON, Gate A/B reports, `IsolationProof`, and explicit error details.
  - `ledger_entries`: strictly append-only table recording every outbound OpenRouter request (`1 HTTP call == 1 row`).
  - `human_judgments`: user's own verdict and rationale per run.
- **Live SSE Progress Watching (`RunEventBus`, Turn 4):**
  - `GET /api/runs/{run_id}/stream` pushes typed Server-Sent Events as each role transitions through `QUEUED`, `RUNNING`, `VALIDATING`, `RETRYING`, `PASSED`, and `FAILED`.
  - Events reflect real persisted transitions with elapsed timing and error codes—never synthetic progress bars or silent spinners.
  - The stream closes after `run_terminal`, or straight after the snapshot when no task is executing the run.
- **Single-Process Deployment:**
  - Active tasks, SSE queues, budget reservations, and rate limits are held in memory, and startup recovery assumes no other live worker. Run `uvicorn src.api.app:app --workers 1 --timeout-graceful-shutdown 10`.

---

## 4. Failure Handling in Code (The 4 Dispatch Choices)

| Choice | Policy in The Tribunal | Runtime Enforcement |
| --- | --- | --- |
| **1. Retry** | Bounded Gate A repair loop: up to **2 retries** per agent (`max_retries=2`) on schema or Gate A rule failure. | `OpenRouterClient._call_validated_agent` re-prompts with **only** the exact violation lines (`- [CODE] field: message`), never echoing the invalid assistant response. Each HTTP attempt writes exactly 1 ledger row after validation finishes. |
| **2. Reassign** | **1-shot fallback** to the role's configured `fallback` model on transient provider failure, after bounded backoff when the primary is rate limited. | On HTTP `429` from the primary, `OpenRouterClient` waits and retries the primary up to **2 times**: a positive numeric `Retry-After` clamped to 0.5–8s, otherwise 2s then 4s plus up to 0.75s of jitter. It then switches once to `ModelSelection.fallback`. HTTP `502`/`503`/`504`, timeouts, and transport errors switch immediately, and the fallback itself is never retried. Every attempt writes its own ledger row before any wait, so no reservation or DB session is held while sleeping. Non-retryable `4xx` errors (e.g., `401`) fail immediately with zero fallback. |
| **3. Use a simpler result** | **EXPLICITLY REJECTED** for verdicts. | No blank card, placeholder text, default verdict, majority substitute, or downgraded prose summary is ever returned in place of a failed ruling—doing so violates the Loud Failure Only invariant. |
| **4. Stop and escalate** | Halt affected downstream work, persist loud failure state, and escalate to the human user. | Exhausted advocate retries/errors set `FAILED_STAGE_1` and block Stage 2. Exhausted judge failures (or `simulate_failure_role`) set `PARTIAL_FAILURE` while keeping peer verdicts intact. A paid call reserves its worst-case cost before dispatch; if recorded spend plus reservations would break any cap, it raises `BudgetExceededError` (`0` HTTP calls). Any `BUDGET_EXCEEDED` agent sets the run to `BUDGET_EXCEEDED`, taking precedence over `FAILED_STAGE_1` and `PARTIAL_FAILURE`, while passing briefs and rulings stay readable. Shutdowns and crashes finalize unfinished agents as `INTERRUPTED`; unsavable results become `PERSISTENCE_ERROR`. All failed cards expose exact diagnostics and targeted retry via `POST /api/runs/{run_id}/retry/{role_id}`. |

---

## 5. Expected Cost & Gain

- **Cost Profile (Bounded by `config/models.json`):**
  - **`free` preset** (default, ADR-006): zero-cost OpenRouter `:free` models with `openrouter/free` fallback; **$0.00 per run**, limited by OpenRouter's daily request quota.
  - **`economy` preset** (`deepseek/deepseek-v4.1-flash-1214` for all 7 agents): estimated **~$0.005–$0.01 per full 7-agent run** (worst-case higher only if retries trigger, plus one small optional Gate B call per audited output when Gate B is enabled).
  - **`frontier_judges` preset** (Stage 2 upgrade: `deepseek` advocates, `openai/gpt-6.2-sol` / `google/gemini-4-neon` judges): higher per-run cost driven by the 3 judge calls; exact unit economics will be measured in Turn 6 (`docs/BENCHMARK.md`).
  - **`diverse_panel` preset** (Stage 3 planned, rolled out `1 → 2 → 7` runs): heterogeneous model family mix to test agreement vs. framing bias; exact spend measured in Turn 6 (`docs/BENCHMARK.md`).
  - **Hard Financial Ceilings:** `$0.15/run`, `$1.00/day` (UTC), and `$4.00` lifetime, with yellow alert at `80%` and hard `BUDGET_EXCEEDED` block at `100%` using `Decimal` arithmetic. Paid calls reserve `$0.02` each while in flight; a call costing more than its reservation can overshoot by the difference.
- **Latency & Structural Gain:**
  - Parallel fan-out cuts wall-clock execution from **~7 sequential LLM hops** to **2 concurrent hops** (`max(4 advocates) + max(3 judges)`), excluding retries or optional Gate B.
  - Token consumption stays strictly linear at the **7 required roles** (no hidden planner/summarizer agent multiplying tokens), while Gate A barriers prevent wasting Stage 2 judge tokens on malformed or ungrounded Stage 1 briefs.
  - Budget artifacts report full latency distributions (`min`, `median`, `p95`, `max`) rather than a lone mean so slow tail calls and timeouts stay visible.
