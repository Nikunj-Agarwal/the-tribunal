# Benchmarks — The Tribunal

**Audience:** Course reviewers and engineers comparing presets or checking for order bias.

**Current state:** The paid presets were measured on 23 December 2026 (Turn 12). `economy` completed. `frontier_judges` lost one judge to timeouts, and `diverse_panel` never got past Stage 1 in two runs. Every number below comes from a saved report in [`benchmarks/`](benchmarks/), the ledger, or `ADR-006`.

| Question | Answer so far |
| --- | --- |
| Do verdicts change when the briefs are reversed? | Not in 9 `economy` pairs (3 per judge) or 3 `frontier_judges` pairs (1 per judge). This is a small sample on one case. It does not prove there is no order bias. |
| How do the presets compare on latency, Gate A, Gate B, and cost? | See Section 2. One or two runs per preset, so these are examples and not rates. |
| Does any run hit the $0.15 cap? | No. The most expensive run cost $0.0806 in the ledger. |
| Does the `diverse_panel` work end to end? | Not shown. Both runs ended `FAILED_STAGE_1`, so its judges and audits are still not measured. |
| Is `z-ai/glm-5.3:free` dependable? | Not on 22 December 2026. It refused 9 of 9 benchmark requests with HTTP 429, and later 27 of 27 on the live site. Since Turn 8 it is only the `free` fallback ([`ADR-006`](DECISIONS.md)). |

## 1. Offline harness checks (not measurements)

Mocked replies, an in-memory database, and no network. These runs show only that the harness works.

| Command | Result |
| --- | --- |
| `run_benchmarks order-bias --dry-run` | 6 mocked calls, 3 complete pairs |
| `run_benchmarks presets --dry-run` | 56 mocked calls: 4 presets x (7 agents + 7 audits) |

`tests/test_gate_b_and_benchmarks.py` also checks brief order, pairing, the call limit, and the refusal to run live without `--max-calls`.

## 2. Preset comparison on `TRB-JS-001`, Gate B on (live, paid)

- **When:** 2026-12-23, 16:49 to 16:58 IST, from a local machine with the local SQLite ledger
- **Command, once per preset:** `.venv\Scripts\python.exe -m src.scripts.run_benchmarks presets --preset <name> --repeats 1 --max-calls 56`
- `diverse_panel` was repeated once because its first run never reached the judges. Both runs are shown.

| Preset | Run ID | Status | HTTP calls | Agent cost | Audit cost | Total |
| --- | --- | --- | --- | --- | --- | --- |
| `economy` | `b1fc2e38-0dc8-4115-ac54-2fe42a850e9d` | `COMPLETED` | 15 | $0.0088 | $0.0052 | **$0.0140** |
| `frontier_judges` | `bef7c081-9f85-44e3-8ad4-445148390ef9` | `PARTIAL_FAILURE` | 19 | $0.0663 | $0.0097 | **$0.0760** plus two timed-out calls recorded at $0 |
| `diverse_panel` #1 | `a5c73daf-4b6e-4859-bfd9-6d80a7748225` | `FAILED_STAGE_1` | 6 | $0.0095 | none | **$0.0095** |
| `diverse_panel` #2 | `cc113f3b-005a-4ed1-9716-99e92859dd63` | `FAILED_STAGE_1` | 6 | $0.0091 | none | **$0.0091** plus two timed-out calls recorded at $0 |

### Latency per call

Every request counts, including retries and timeouts.

| Preset | Calls | Min | Median | P95 | Max |
| --- | --- | --- | --- | --- | --- |
| `economy` agents | 8 | 6.6 s | 16.0 s | 27.1 s | 29.4 s |
| `economy` audits | 7 | 3.4 s | 9.4 s | 24.9 s | 26.0 s |
| `frontier_judges` agents | 11 | 4.6 s | 18.1 s | 60.0 s | 60.0 s |
| `frontier_judges` audits | 8 | 6.5 s | 19.1 s | 26.8 s | 28.2 s |
| `diverse_panel` #1 agents | 6 | 5.6 s | 10.2 s | 26.3 s | 31.1 s |
| `diverse_panel` #2 agents | 6 | 7.2 s | 27.1 s | 45.0 s | 45.0 s |

All runs except `economy` shared the machine and the API key with other benchmark processes, so their latencies may be slightly high.

### Gate A and Gate B

| Preset | Agents called | Gate A first try | Gate A after retry | No accepted output | Gate B clean | Gate B flagged | Audits failed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `economy` | 7 | 7 | 0 | 0 | 3 | 4 | 0 |
| `frontier_judges` | 7 | 4 | 2 | 1 | 2 | 4 | 0 |
| `diverse_panel` #1 | 4 | 3 | 0 | 1 | - | - | - |
| `diverse_panel` #2 | 4 | 3 | 0 | 1 | - | - | - |

| Gate B check | `economy` flags | `frontier_judges` flags |
| --- | --- | --- |
| `guesses_labeled` | 3 | 4 |
| `fact_citation_fidelity` | 2 | 3 |
| `must_admit_present` | 2 | 1 |
| `must_not_respected` | 1 | 1 |
| `fair_opposition`, `no_hindsight` | 0 | 0 |

### What went wrong

- **`frontier_judges`, Judge A (Kant):** `openai/gpt-6.2-sol` timed out at 60 s, and so did the fallback `google/gemini-4-neon`. The card is `FAILED` with `OPENROUTER_TIMEOUT`. Judges B and C kept their rulings. The budget cap was not the cause.
- **`diverse_panel` #1, Grey Worm:** `minimax/minimax-m3.1-flash` failed Gate A three times: one schema error, then two closings over 120 words (the last had 136).
- **`diverse_panel` #2, Tyrion:** `qwen/qwen3.8-flash` returned invalid JSON, then timed out at 45 s, and so did the fallback `qwen/qwen3.7-plus`.
- **DeepSeek advocates run out of tokens:** four advocate replies (one on `economy`, three on `frontier_judges`) used all 4,096 output tokens and came back empty or cut off. All four agents recovered on retry.
- **Gate B can still run out of tokens:** two of eight audit calls on `frontier_judges` returned nothing after 6,144 tokens. The automatic retry recovered both, so every audit finished.

## 3. Order bias (live, paid)

Each judge reads the same four authored briefs from `assets/benchmarks/trb-js-001_briefs.v1.json`, in canonical and in reversed order. The briefs are test input, not model output.

- **When:** 2026-12-23, 16:51 to 16:58 IST
- **Command:** `.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --preset <name> --repeats 1 --max-calls 24`. The three `economy` repeats ran as three processes, so there are three reports.

| Preset | Judge | Pairs | Canonical order | Reversed order | Changed |
| --- | --- | --- | --- | --- | --- |
| `economy` | Judge A (Kant) | 3 | `NOT JUSTIFIED` x3 | `NOT JUSTIFIED` x3 | 0 |
| `economy` | Judge B (Mill) | 3 | `JUSTIFIED` x3 | `JUSTIFIED` x3 | 0 |
| `economy` | Judge C (Arendt) | 3 | `NOT JUSTIFIED` x3 | `NOT JUSTIFIED` x3 | 0 |
| `frontier_judges` | Judge A (Kant) | 1 | `NOT JUSTIFIED` | `NOT JUSTIFIED` | 0 |
| `frontier_judges` | Judge B (Mill) | 1 | `JUSTIFIED` | `JUSTIFIED` | 0 |
| `frontier_judges` | Judge C (Arendt) | 1 | `NOT JUSTIFIED` | `NOT JUSTIFIED` | 0 |

Within each preset one model answered every trial: `deepseek/deepseek-v4.1-flash-1214` on `economy`, `openai/gpt-6.2-sol` on `frontier_judges`.

| Report | Calls | Cost | Min | Median | P95 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| [`economy` repeat 1](benchmarks/2026-12-23_165150_order-bias_economy_r1.json) | 7 | $0.0077 | 21.9 s | 25.8 s | 44.7 s | 49.4 s |
| [`economy` repeat 2](benchmarks/2026-12-23_165150_order-bias_economy_r2.json) | 7 | $0.0161 | 17.7 s | 28.9 s | 44.4 s | 46.4 s |
| [`economy` repeat 3](benchmarks/2026-12-23_165150_order-bias_economy_r3.json) | 6 | $0.0106 | 22.6 s | 29.8 s | 41.9 s | 42.5 s |
| [`frontier_judges`](benchmarks/2026-12-23_165551_order-bias_frontier_judges.json) | 6 | $0.1591 | 24.0 s | 25.3 s | 31.2 s | 31.4 s |

What this does and does not show:

- No verdict changed with the order, and no judge changed its verdict between repeats.
- Each judge may simply have a stable answer on this case. A closer case could behave differently, and only the verdict label is compared, not the reasoning.
- Three pairs per judge can miss a small effect. One pair per judge on `frontier_judges` cannot be told apart from ordinary variation.

## 4. What it cost

| Source | Amount |
| --- | --- |
| Ledger, 72 calls in 8 reports | **$0.3021** |
| OpenRouter's own usage meter for the key, before the first run and at 17:00 IST | $0.1040 to $0.4823, a rise of **$0.3782** |

The app records a timed-out call at $0, because no usage data arrives, but the provider may still bill it. Four calls timed out here. That may explain the gap, but it was not traced call by call, and the meter also updates late. Recording a cost for paid timeouts is an open item in the [`ROADMAP`](ROADMAP.md).

Raw preset reports: [`economy`](benchmarks/2026-12-23_164948_presets_economy.json), [`frontier_judges`](benchmarks/2026-12-23_165150_presets_frontier_judges.json), [`diverse_panel` #1](benchmarks/2026-12-23_165150_presets_diverse_panel.json), [`diverse_panel` #2](benchmarks/2026-12-23_165551_presets_diverse_panel_run2.json).

## 5. Live order-bias run on `free` (partial)

- **When:** 2026-12-22, 16:09 to 16:12 IST
- **Command:** `.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --preset free --repeats 1 --max-calls 12`
- **Input:** the authored briefs in `assets/benchmarks/trb-js-001_briefs.v1.json`. They are test input, not model output.
- **Planned:** 3 judges x 2 orders x 1 repeat = 6 rulings
- **Run IDs:** `84fc5cd0-b7d2-498a-b38f-e0a7175ac7cd` (canonical order), `89602042-b23a-40fb-a73e-ef0921338a5f` (reversed order)
- **Raw report:** [`benchmarks/2026-12-22_160928_order-bias_free.json`](benchmarks/2026-12-22_160928_order-bias_free.json)

| Judge | Canonical order | Reversed order | Pair |
| --- | --- | --- | --- |
| Judge A (Kant) | `NOT JUSTIFIED`, passed Gate A first try | No verdict: `OPENROUTER_TIMEOUT` | Incomplete |
| Judge B (Mill) | No verdict: `OPENROUTER_TIMEOUT` | No verdict: `CALL_LIMIT_REACHED` | Incomplete |
| Judge C (Arendt) | Not run | Not run | Incomplete |

All 12 permitted calls were used, at $0. The ledger holds 12 matching rows.

| Model requested | Calls | Outcome | Latency |
| --- | --- | --- | --- |
| `z-ai/glm-5.3:free` | 9 | 9 x HTTP 429 ("temporarily rate-limited upstream") | 778–1973 ms |
| `openrouter/free` (fallback) | 3 | 1 answer, served by `nvidia/nemotron-3-ultra-550b-a55b:free`; 2 timeouts at 60 s | 42,387 ms for the answer |

What this does and does not show:

- It says nothing about order bias. There is one verdict and no pair to compare.
- The report's overall median (954 ms) describes refusals, not answers. Only one call produced a ruling.
- Each of the first three trials used 4 calls: 3 refused by GLM and 1 fallback. At that rate, 6 trials need 24 calls, so a limit of 12 could not finish.
- The limit held: the thirteenth request was refused before it was sent.

It was not repeated, to keep the daily free quota for deployment.

## 6. Turn 4.1 model diagnostic (live, one call per model)

One call each with the real `jon_snow` prompt, `max_tokens=4096`, low reasoning effort, and a 90 s limit. These calls bypassed the app client, so they have **no ledger rows**. Source: [`ADR-006`](DECISIONS.md).

| Model | HTTP | Latency | Completion tokens | Reasoning tokens | Gate A |
| --- | --- | --- | --- | --- | --- |
| `nvidia/nemotron-3.5-super-vl:free` | 200 | 56.6 s | 4096 (truncated) | 3832 | Failed (`INVALID_JSON`) |
| `google/gemma-4-26b-a4b-it:free` | 429 | 0.8 s | - | - | Not reached |
| `google/gemma-4-31b-it:free` | 429 | 0.8 s | - | - | Not reached |
| `z-ai/glm-5.3:free` | 200 | 12.9 s | 728 | 0 | Passed |

One call per model shows what can happen, not how often.

## 7. Commands to repeat or extend this

Each command spends real money. The $0.15 run, $1.00 daily, and $4.00 lifetime caps stop new calls, but they are not exact limits: a call that costs more than its $0.02 reservation can overshoot them. One `openai/gpt-6.2-sol` ruling cost $0.027 on average in the order-bias runs.

```powershell
.venv\Scripts\python.exe -m src.scripts.run_benchmarks presets --preset diverse_panel --repeats 1 --max-calls 56
.venv\Scripts\python.exe -m src.scripts.run_benchmarks presets --preset frontier_judges --repeats 1 --max-calls 56
.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --preset economy --repeats 3 --max-calls 72
```

The limits allow 4 calls per ruling, brief, or audit. Gate A and empty-reply retries can still use them up. If the call limit or a budget cap refuses a call, the report says it stopped early and the command exits with code 1. Add `--dry-run` to test a command for free.

## 8. How to read these results

- **Results are per judge.** The harness never adds up verdicts across judges.
- **One repeat proves nothing.** A changed verdict may be ordinary variation between runs. Compare several repeats.
- **A pair answered by two different models is marked not comparable.** This is likely on `free`, where `openrouter/free` picks the model.
- **Judge temperature may be ignored.** On 22 December 2026 the OpenRouter catalog did not list `temperature` for several paid models, including `openai/gpt-6.1-terra` and `anthropic/claude-haiku-5.5`.
- **The auditor is not always independent.** On `economy` it is the same model as every agent, on `free` the router may pick the same model, and on `frontier_judges` it is the same model as the advocates. Only `diverse_panel` uses a model that no agent uses.
- **Catalog checks are not quality checks.** The `diverse_panel` models exist and accept our parameters, yet one advocate failed in each live run (Section 2).
