# Lessons Learned — Reusable Engineering Rules

Generalizable rules distilled from Turns 1–13 of **The Tribunal**. Read this document before planning any build turn, and append new reusable rules whenever a bug, environment issue, or design correction exposes a transferable lesson.

1. **Verify the active Python interpreter and pip index config before creating `.venv`.**
   Inspect which interpreter launches cleanly and check `pip config list` before installing dependencies to avoid broken base Conda DLLs (such as `pyexpat` import failures) and unreachable `extra-index-url` mirrors. When extra-index mirrors stall installs, isolate with `PIP_CONFIG_FILE=nul` (lowercase on Windows, because pip ignores uppercase `NUL`; `/dev/null` elsewhere) and bounded timeouts (`--retries 1 --timeout 3`).

2. **Defer `ledger_entries` writes until after Gate A validation completes.**
   For HTTP 200 LLM responses, validate the output first and write the single ledger row with the final attempt status (`SUCCEEDED`, `RETRIED`, or `FAILED`) afterward. This guarantees `1 outbound HTTP call == 1 ledger row` and prevents double-billing during retries.

3. **Never hold a SQLAlchemy `Session` open across an `await` network call.**
   Use short-lived synchronous sessions obtained from `session_factory` exclusively around discrete database reads and writes (pre-call budget checks and post-call ledger writes). Release every connection before awaiting HTTP I/O so slow or failed calls never starve connection pools or leave transactions dangling.

4. **Use `Decimal` for spend-cap percentage checks and a `UTCDateTime` `TypeDecorator` across dialects.**
   Avoid binary float rounding bugs in 80%/100% budget-cap comparisons by converting amounts via `Decimal(str(...))`. Normalize timestamps to timezone-aware UTC through a custom SQLAlchemy `TypeDecorator` so local SQLite and production PostgreSQL behave identically on UTC day-boundary rollups.

5. **Keep `blind_spots` out of advocate prompts and reserve them for evaluation/auditing.**
   Always enforce `inject_blind_spots_into_prompt = false` in advocate role assets and verify it in automated asset checks. Exposing an advocate's known blind spots inside its live prompt leaks rubric criteria and weakens adversarial realism; keep them strictly for Gate B audits and offline evaluations.

6. **Treat `ledger_entries` as append-only.**
   Expose only insert and read helpers (`record_ledger_entry`, `list_ledger_entries`) with no update or delete repository functions. An append-only financial ledger preserves a tamper-resistant audit trail for token counts, costs, latencies, and retry history.

7. **State output schemas and hard rules explicitly at both the head and foot of agent prompts, and verify them deterministically in code.**
   Long role profiles and fenced inputs dilute instructions placed in only one position. Repeat critical rules and exact output schema constraints at the top and bottom of prompts for clarity, while relying on deterministic Gate A validators—never prompt compliance alone—to enforce contracts at runtime.

8. **Redact secrets before truncating text, never after.**
   Truncation can cut a key in half, and the surviving prefix no longer matches any redaction pattern. Test with a secret that straddles the cut and matches no known key format.

9. **Bound outbound calls with a total deadline, not only `httpx.Timeout`.**
   `httpx` timeouts apply to each read, so a server dripping one byte at a time never trips them. Wrap the whole request and body read in `asyncio.timeout(...)`.

10. **Sanitize model text before every database write.**
    `json.loads` accepts lone UTF-16 surrogates and NUL characters that SQLite or PostgreSQL refuse to store. Replace or strip them recursively, because one unsavable character can otherwise strand a run.

11. **Constrain and JSON-encode user-supplied values interpolated into a system prompt.**
    XML fencing protects only what sits inside the fence. Enum-like inputs such as verdict labels need a strict character allowlist at the schema and `json.dumps` at the point of interpolation.

12. **Inspect every result of `asyncio.gather(..., return_exceptions=True)`.**
    The flag turns exceptions into return values, so ignoring the results hides failures completely. Log each exception and persist a loud `FAILED` state for the task that raised it.

13. **Reserve budget before dispatching concurrent work.**
    Checking recorded spend lets every parallel call pass before any cost is written. Hold a worst-case reservation from the check until the ledger row commits.

14. **Give in-memory task state a recovery path.**
    A restart loses active tasks but not their database rows. Finalize unfinished work on cancellation and again at startup, and never let a stream wait on a run that nothing is executing.

15. **Prove a regression test fails without its fix.**
    Revert or mutate each fix in a scratch copy and confirm a test catches it. A test that accepts either outcome, or asserts current behaviour, confirms the bug instead of catching it.

16. **Test free and reasoning models on real prompts before locking them as defaults.**
    A model can exist in the catalog and accept every parameter, yet spend its output budget on hidden reasoning or miss the deadline. Measure latency, reasoning tokens, and validator results with the production prompt, token cap, and timeout.

17. **Close `EventSource` yourself, and test the page with the server killed.**
    Browsers reconnect after a normal end of stream, so a finished run would be polled forever. Close the stream on the terminal event, take over reconnection on errors, and say at once that updates have stopped. Static tests cannot catch a page that keeps showing "running" while the server is gone.

18. **Add jitter after clamping a wait, not before.**
    Clients that hit the clamp all land on the same value, so jitter added earlier is cut off. Jitter server-supplied waits such as `Retry-After` too, because clients throttled together receive the same header.

19. **Size a call limit from the worst case per trial, not from the number of trials.**
    One trial on a throttled primary costs 4 requests: 3 refusals and 1 fallback. A 12-call limit covered 3 of 6 planned rulings, and the live run ended without one complete pair.

20. **Check accepted parameter values, not only parameter names.**
    A catalog can list `reasoning` for a model that rejects `low`. Read the allowed values before setting one, or the first paid call may fail with HTTP 400.

21. **Decide the required outcome before starting optional work.**
    Fix the run status first, then run audits that can write only to their own column. A timeout, crash, or budget stop in the optional step then cannot change a finished result.

22. **State the scope of every "never", then test just outside it.**
    "Audits never take a judge's budget" held within one Stage 2 pass, but failed for a later retry and for a second run sharing the daily cap. Check retries, concurrent runs, and crash windows before writing an absolute claim.

23. **When a cleanup skips recent items, run it again later.**
    Startup recovery that ignores recently updated runs protects a live deploy, but a run that crashed seconds before the restart is skipped too, and would show "running" forever. Repeat the check after the cutoff has passed.

24. **Read the ledger of the first live run before trusting a default.**
    Offline tests passed while the live primary refused 27 of 27 calls. Count outcomes per requested model, including the failures of the model you plan to switch to.

25. **Read the request schema of the exact endpoint you will call.**
    Models from one family can take different parameters, and hosted and self-hosted versions of one model can differ too. Compare every field you send, including value ranges, and note whether unknown fields are refused.

26. **After reverting a merge, restore the records it deleted.**
    `git revert` removes the turn's history file, log entry, and lessons along with its code. Bring the records back, mark them as reverted, and link the revert commit, or the audit trail loses the decision it should explain.

27. **Size `max_tokens` for hidden reasoning plus the visible reply, and log `finish_reason`.**
    OpenRouter counts both against one limit, so a reasoning model can return empty or cut-off JSON that looks like a parser bug. Set the limit well above the reply size, use only one of `reasoning.effort` and `reasoning.max_tokens`, and check each provider's own output limit.

28. **Let users retry a check that failed to run, never one that gave an answer.**
    Repeating a finished audit invites asking again until the answer is favourable. Enforce the difference on the server, because a hidden button does not stop a direct request.

29. **Match evidence to the system it claims to describe.**
    An export can be valid and still come from another database. Look its run ID up on the live service, and compare ledger IDs, before calling it live evidence.

30. **Compare the ledger with the provider's own meter after paid runs.**
    A timed-out call returns no usage data, so the app records $0 while the provider may still bill it. Only an outside total can show that gap.

31. **Run paid checks one at a time when the balance is low.**
    OpenRouter counts calls in flight against the remaining credit, so parallel runs can get HTTP 402 before the money is spent. The app's own caps do not see the provider's balance.

32. **Apply a "same" or "different" rule to fallbacks, not only to primaries.**
    A setup can meet the rule on paper and break it on the first timeout. List every model a role can reach, check the whole set for collisions, and enforce that in the config validator.

33. **Change the control when you change the experiment.**
    Raising limits on one side of a comparison adds a second difference. Give both sides the same settings, measure both again, and compare the actual request bodies in a test.

34. **A router is not a model.**
    One slug such as `openrouter/free` can be answered by several LLMs in one run. Before claiming "same model", read the model that answered from the ledger, not the slug that was requested.

35. **Choose models with the real prompt and the real validator.**
    Uptime and supported parameters did not show that one model took 46 s or that another kept missing a word limit. A few cents of single, unretried calls did.

36. **After changing a key, prove it on the exact deployment with one cheap call.**
    A saved setting may not be deployed, or may sit on another project that serves the same code. Compare the run list and the spend total to identify the site, and start a full run only after a single call has passed. A key's spending limit is not its account balance.
