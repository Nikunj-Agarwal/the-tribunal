# Benchmarks — The Tribunal

**Audience:** Course reviewers and engineers comparing presets or checking for order bias.

**Current state:** The harness works offline. The one live run was cut short by free-tier rate limits, so **order bias is not measured yet**, and no paid preset has been run. Every live number below comes from a saved report, the ledger, or `ADR-006`.

| Question | Answer so far |
| --- | --- |
| Do verdicts change when the briefs are reversed? | Not measured. No judge returned a verdict in both orders. |
| How do the presets compare on latency, Gate A, Gate B, and cost? | Not measured. |
| Is `z-ai/glm-5.3:free` dependable? | Not on 22 December 2026. It refused 9 of 9 benchmark requests with HTTP 429, and later 27 of 27 on the live site. Since Turn 8 it is only the `free` fallback ([`ADR-006`](DECISIONS.md)). |

## 1. Offline harness checks (not measurements)

Mocked replies, an in-memory database, and no network. These runs show only that the harness works.

| Command | Result |
| --- | --- |
| `run_benchmarks order-bias --dry-run` | 6 mocked calls, 3 complete pairs |
| `run_benchmarks presets --dry-run` | 56 mocked calls: 4 presets x (7 agents + 7 audits) |

`tests/test_gate_b_and_benchmarks.py` also checks brief order, pairing, the call limit, and the refusal to run live without `--max-calls`.

## 2. Live order-bias run on `free` (partial)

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

## 3. Turn 4.1 model diagnostic (live, one call per model)

One call each with the real `jon_snow` prompt, `max_tokens=4096`, low reasoning effort, and a 90 s limit. These calls bypassed the app client, so they have **no ledger rows**. Source: [`ADR-006`](DECISIONS.md).

| Model | HTTP | Latency | Completion tokens | Reasoning tokens | Gate A |
| --- | --- | --- | --- | --- | --- |
| `nvidia/nemotron-3.5-super-vl:free` | 200 | 56.6 s | 4096 (truncated) | 3832 | Failed (`INVALID_JSON`) |
| `google/gemma-4-26b-a4b-it:free` | 429 | 0.8 s | - | - | Not reached |
| `google/gemma-4-31b-it:free` | 429 | 0.8 s | - | - | Not reached |
| `z-ai/glm-5.3:free` | 200 | 12.9 s | 728 | 0 | Passed |

One call per model shows what can happen, not how often.

## 4. Paid presets: not measured (no paid credits)

| Preset | Order bias | Preset comparison |
| --- | --- | --- |
| `economy` | Not measured | Not measured |
| `diverse_panel` | Not measured | Not measured |
| `frontier_judges` | Not measured | Not measured |

These commands need a key with credits. Each spends real money. The $0.15 run, $1.00 daily, and $4.00 lifetime caps stop new calls, but they are not exact limits: a call that costs more than its $0.02 reservation can overshoot them. At the OpenRouter catalog price on 22 December 2026, one `openai/gpt-6.2-sol` judge can cost about $0.08 in output tokens alone, and three run in parallel.

```powershell
.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --preset economy --repeats 3 --max-calls 72
.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --preset diverse_panel --repeats 3 --max-calls 72
.venv\Scripts\python.exe -m src.scripts.run_benchmarks order-bias --preset frontier_judges --repeats 3 --max-calls 72
.venv\Scripts\python.exe -m src.scripts.run_benchmarks presets --preset economy --repeats 1 --max-calls 56
.venv\Scripts\python.exe -m src.scripts.run_benchmarks presets --preset diverse_panel --repeats 1 --max-calls 56
.venv\Scripts\python.exe -m src.scripts.run_benchmarks presets --preset frontier_judges --repeats 1 --max-calls 56
```

The limits allow 4 calls per ruling, brief, or audit. Gate A and empty-reply retries can still use them up. If the call limit or a budget cap refuses a call, the report says it stopped early and the command exits with code 1. Add `--dry-run` to test a command for free.

## 5. How to read future results

- **Results are per judge.** The harness never adds up verdicts across judges.
- **One repeat proves nothing.** A changed verdict may be ordinary variation between runs. Compare several repeats.
- **A pair answered by two different models is marked not comparable.** This is likely on `free`, where `openrouter/free` picks the model.
- **Judge temperature may be ignored.** On 22 December 2026 the OpenRouter catalog did not list `temperature` for several paid models, including `openai/gpt-6.1-terra` and `anthropic/claude-haiku-5.5`.
- **The auditor is not always independent.** On `economy` it is the same model as every agent, on `free` the router may pick the same model, and on `frontier_judges` it is the same model as the advocates. Only `diverse_panel` uses a model that no agent uses.
- **Catalog checks are not quality checks.** The `diverse_panel` models exist and accept our parameters. Whether they pass Gate A is unknown.
