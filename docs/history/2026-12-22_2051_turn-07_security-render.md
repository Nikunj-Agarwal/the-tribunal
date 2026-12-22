# Turn 07 — Security Headers, PostgreSQL Readiness, and Render Blueprint

- **Timestamp:** 2026-12-22 20:51 IST
- **Branch:** `turn-7-security-render` (from `main` at `d679ce7`)
- **Commit SHA:** `PENDING` *(backfilled in Turn 8)*

## 1. Functional completeness
- **Headers:** a strict CSP and three other security headers on every response, including 413 and 500 errors. The UI files are revalidated on each load.
- **API docs:** `DISABLE_OPENAPI_DOCS=true` removes `/docs`, `/redoc`, and `/openapi.json`.
- **PostgreSQL:** 10s connect timeout, pre-ping, spend summed in SQL, and NUL characters refused with HTTP 422. `psycopg[binary]` was already a dependency.
- **Overlapping deploys:** recovery skips runs updated in the last 180s.
- **Gate B:** off by default on `free`, on for paid presets, and left alone once the user sets it.
- **`render.yaml`:** one free web service, one free database, one worker.
- **Not complete:** nothing is deployed yet.

## 2. Sound verification
- `ruff`, `mypy --strict src` (27 files), `validate_assets` (9/9), and `node --check src/static/app.js`: passed.
- `pytest -v`: 250 passed, 0 warnings (218 existing, 32 new).
- 10 deliberate breakages in a scratch copy were each caught.
- The Render start command ran from a clean export, with the package installed separately by `pip install .` (without its dependencies). `/`, `/static/app.js`, `/health`, and an SSE stream answered correctly; the docs paths returned 404.
- Browser pass on that server: Gate B default for all 4 presets and after manual changes, Protocol and Budget views, latency bars, and both JSON downloads, whose saved files were opened and parsed. The CSP blocked an injected inline script, and the app itself caused no violation.
- **Not tested:** a live PostgreSQL server (none was available locally), Render, and live model calls.

## 3. Engineering hygiene
- No schema migration, new table, or new dependency.
- The header middleware is plain ASGI, so SSE streams are not wrapped or buffered.
- `SUM` adds binary float error, so totals are rounded to 10 decimals before cap checks.
- Six crash-recovery tests now backdate `updated_at`. No assertion was removed or loosened.

## 4. Rationale & communication
- **Added beyond the request:** a sweep that repeats recovery every 180s. Without it, a run that crashed less than 180s before a restart would show "running" until some later restart, which breaks invariant 3 (loud failure).
- **Added beyond the request:** a 500 handler with Starlette's default text. Starlette sends unhandled errors outside all middleware, so they would have lacked the headers.
- The app must start from the repository root. The installed package leaves out `static/`, `assets/`, and `config/`; `uvicorn` puts the working directory first, so the Render command finds them.

## 5. Full auditability
- **Updated:** `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`, `docs/LESSONS_LEARNED.md`, `CHANGELOG.md`, `.env.example`.
- **Backfilled:** Turn 6 as `dc39661` (merge `d679ce7`).
- **Open risks:**
  - `TRUSTED_PROXY_HOPS=1` is an assumption. If Render adds more proxies, visitors share one rate limit. Measure it on the live site.
  - A run ID containing a NUL (`/api/runs/%00`) probably still returns a 500 on PostgreSQL.
  - With docs enabled locally, the CSP leaves `/docs` blank.
  - `README.md` still lists Turn 7 as upcoming; Turn 8 rewrites it.
  - Still deferred: reservation cost for timed-out paid calls, and per-model fallback prices.
