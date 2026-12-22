# Turn 07b — Container Image and Railway Config

- **Timestamp:** 2026-12-22 21:11 IST
- **Branch:** `turn-7b-docker-railway` (from `main` at `1323e4f`)
- **Commit SHA:** `PENDING` *(backfilled in Turn 8)*

## 1. Functional completeness
- `Dockerfile`, `.dockerignore`, and `railway.json` let any container host run the app. `render.yaml` is unchanged.
- **Not complete:** nothing is deployed yet.

## 2. Sound verification
- `ruff`, `mypy --strict src`, `validate_assets`, and `node --check`: passed. `pytest -v`: 253 passed, 0 warnings (3 new).
- The files the image copies were installed into a fresh environment with runtime dependencies only. The exact `CMD` then served `/health`, `/`, `/static/app.js`, and two API routes, with `PORT` set and without it.
- **Not tested:** `docker build` (the Docker engine was not running), so the Linux base image, `useradd`, and file ownership are unproven. Railway and live PostgreSQL are also untested.

## 3. Engineering hygiene
- No application code changed.
- The app runs as `appuser` with one worker, because active runs are held in memory.

## 4. Rationale & communication
- `python -m uvicorn` puts `/app` ahead of the installed package, which lacks `static/`, `assets/`, and `config/`.
- `SPEC.md` is also copied, because `pyproject.toml` names it as the package readme.
- Plain `pip install` is used. `--no-build-isolation` needs setuptools, which the slim image does not include.
- `.dockerignore` patterns match from the root only, so nested caches and `.env` files use the `**/` prefix.

## 5. Full auditability
- **Updated:** `CHANGELOG.md`, `docs/ROADMAP.md`, `docs/AUDIT_TRAIL.md`. Turn 7 backfilled as `555bdfb` (merge `1323e4f`).
- **Open risk:** Railway variables must be set by hand. Without `DATABASE_URL`, the app falls back to SQLite and loses its data on each deploy.
