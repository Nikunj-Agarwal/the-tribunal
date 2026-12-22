# DESIGN_SPEC.md — The Tribunal UI Specification

## Guiding Standard (Norman & Legibility)
Clarity over polish. Every screen must narrow the Gulf of Execution (make valid actions obvious and invalid submissions impossible) and the Gulf of Evaluation (reveal the exact live state of every agent and admit every failure loudly).

## 1. User Flow (Happy & Failure Paths)
1. **Arrive:** User lands on the Case Setup view with `TRB-JS-001` preloaded and readable. A secondary tab allows editing the Charge Sheet or creating a custom Charge Sheet in the exact schema. A left/top archive drawer lists past runs.
2. **Convene:** User optionally chooses Model Preset (`Economy` vs. `Frontier Judges`), toggles `Gate B Semantic Audit`, or picks one of the 7 roles in the clearly labeled `Failure-mode test` dropdown, then clicks **Convene Tribunal**.
3. **Live Progress (<1s acknowledgment):** View transitions immediately to the live 2-Stage Tribunal Board showing Stage 1 (4 Advocate status tiles) and Stage 2 (3 Judge status tiles, locked until Stage 1 barrier clears). Each tile shows live status (`QUEUED`, `RUNNING 4.2s`, `VALIDATING`, `RETRY 1/2`, `PASSED`, `FAILED`).
4. **Protocol View (Completed):** Once Stage 2 finishes, the 3 Judge Verdicts occupy the primary viewport side by side. Advocate briefs sit below. Human Final Judgment and Audit/Cost Drawer sit at the bottom.
5. **Failure Paths:**
   - *Invalid Charge Sheet:* Inline red field messages explain exactly what is missing; Convene button stays disabled.
   - *Stage 1 Advocate Failure:* Stage 2 remains visibly locked (`BLOCKED: Waiting for all 4 advocates`). Failed advocate tile turns unmistakable red with exact error code, validator diagnostics, and a **Retry Advocate** button.
   - *Stage 2 Judge Failure:* Succeeded judges render normally; the failed judge column renders a red `FAILED — NO VERDICT PRODUCED` card with exact error + **Retry Judge** button.
   - *Budget Exceeded:* Top banner declares `BUDGET CAP REACHED — Paid runs paused`, disables Convene, and keeps past runs fully readable.

## 2. Information Hierarchy (First, Next, Last)
- **First (Primary Decision Surface):** Three equal-width columns side by side:
  - Column 1: **Judge A — Duty and Right** (Kant framework)
  - Column 2: **Judge B — Harm and Liberty** (Mill framework)
  - Column 3: **Judge C — Power and Responsibility** (Arendt framework)
  - **Strict Prohibition:** Zero summary box, zero "2–1 Majority" counter, zero combined recommendation.
  - Each column shows, top to bottom, in `JudgeRuling` field order: Question-by-Question Analysis, Verdict badge (`JUSTIFIED` / `NOT JUSTIFIED`), Main Principle, Reasons with clickable `F1–F8` fact tags (hover/click highlights the exact agreed fact), Strongest Objection & Response, and The Flipping Doubt. A failed judge shows a loud `FAILED` card instead.
- **Next (Supporting Record):** The 4 Advocate Briefs in a balanced 2-column split (Defense: Jon Snow, Tyrion | Prosecution: Daenerys, Grey Worm). Each card shows Position + Closing (with word count badge e.g. `94 / 120 words`) by default, with one-click expand for the 3 Fact-Grounded Points, Strongest Point Against & Rebuttal, and Doubt.
- **Last (Accountability & Engineering Provenance):**
  - **Your Final Judgment Panel:** Reminds the user that the Tribunal never decides for them; lets them select their own verdict and write a brief note saved to the run record.
  - **Audit, Isolation & Cost Panel:** Displays `run_id`, timestamp, total USD cost, budget usage bar, per-agent table (`role_version`, `model_id`, latency, tokens, cost, Gate A/B badges), and an **Inspect Isolation Proof** modal per agent showing the exact top-level input keys sent to that agent.

## 3. Interaction Model
Only the controls required by the task:
- Load `TRB-JS-001` / Edit or Create Custom Charge Sheet
- Select Model Preset & Gate B toggle (+ optional `Failure-mode test` dropdown for any of the 7 roles)
- Convene Tribunal
- Retry Individual Failed Agent
- Expand/Collapse Advocate Briefs & Inspect Agent Audit/Isolation Proof
- Record Human Final Judgment
- Switch between Past Runs in the Archive & Export Run JSON

## 4. Feedback (Slow, Failed, Empty)
- **Slow:** Live SSE status updates within 1 second of clicking Convene, displaying elapsed seconds per running agent and stage progress. Never leave a silent spinner for 20+ seconds.
- **Failed:** High-contrast red border, explicit `FAILED` status label, concise human-readable cause, collapsible raw diagnostic error, and direct retry button.
- **Empty:** Empty run archive displays a single clear prompt: *"No Tribunal runs recorded yet. Convene Case TRB-JS-001 above to generate your first auditable protocol."*
