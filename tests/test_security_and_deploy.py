"""Offline tests for security headers, PostgreSQL readiness, and deployment config."""

from __future__ import annotations

import asyncio
import importlib
import json
import tomllib
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from sqlalchemy.orm import Session, sessionmaker

import src.db.session as session_module
from src.api import create_app
from src.core.assets import AssetBundle, load_asset_bundle
from src.core.openrouter import OpenRouterClient
from src.core.orchestrator import TribunalOrchestrator
from src.core.schemas import BudgetConfig
from src.db import (
    create_db_engine,
    create_run,
    create_session_factory,
    get_or_create_case,
    get_run,
    get_spend_summary,
    init_db,
    list_runs,
    record_ledger_entry,
    session_scope,
)

# `src.api.app` the attribute is the FastAPI instance, so fetch the module by name.
app_module = importlib.import_module("src.api.app")
REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
EXPECTED_HEADERS = {
    "content-security-policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; "
        "form-action 'self'"
    ),
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}


@pytest.fixture()
def assets() -> AssetBundle:
    return load_asset_bundle(REPO_ROOT)


@pytest.fixture()
def memory_db() -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def _refuse_model_calls(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"Unexpected model call to {request.url}")


def _openrouter(assets: AssetBundle, db: sessionmaker[Session]) -> OpenRouterClient:
    return OpenRouterClient(
        session_factory=db,
        models_config=assets.models_config.data,
        api_key="sk-or-test-key-000111222",
        transport=httpx.MockTransport(_refuse_model_calls),
    )


def _app(assets: AssetBundle, db: sessionmaker[Session]) -> FastAPI:
    return create_app(
        session_factory=db,
        openrouter_client=_openrouter(assets, db),
        asset_bundle=assets,
        configure_app_logging=False,
        trusted_proxy_hops=0,
    )


def _http(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def _assert_security_headers(response: httpx.Response) -> None:
    for name, value in EXPECTED_HEADERS.items():
        assert response.headers.get_list(name) == [value]


# ---------------------------------------------------------------------------
# 1. Security headers, caching, and the OpenAPI toggle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/styles.css"])
async def test_ui_files_are_secured_and_revalidated(path: str) -> None:
    async with _http(create_app(configure_app_logging=False)) as http:
        response = await http.get(path)
        assert response.status_code == 200
        _assert_security_headers(response)
        assert response.headers.get_list("cache-control") == ["no-cache"]

        cached = await http.get(path, headers={"If-None-Match": response.headers["etag"]})
        _assert_security_headers(cached)
        assert cached.headers.get_list("cache-control") == ["no-cache"]
        if path != "/":
            assert cached.status_code == 304


async def test_api_and_error_responses_carry_security_headers() -> None:
    app = create_app(configure_app_logging=False)

    @app.get("/boom")
    async def _boom() -> None:
        raise RuntimeError("private detail")

    async with _http(app) as http:
        health = await http.get("/health")
        missing = await http.get("/missing")
        too_large = await http.post("/api/runs", content=b"x" * (64 * 1024 + 1))
        crashed = await http.get("/boom")
    responses = [health, missing, too_large, crashed]
    assert [response.status_code for response in responses] == [200, 404, 413, 500]
    for response in responses:
        _assert_security_headers(response)
        assert "cache-control" not in response.headers
    assert crashed.text == "Internal Server Error"


@pytest.mark.parametrize(
    ("value", "expected_status"), [("true", 404), (" TRUE ", 404), ("false", 200), (None, 200)]
)
async def test_openapi_docs_toggle(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expected_status: int
) -> None:
    if value is None:
        monkeypatch.delenv("DISABLE_OPENAPI_DOCS", raising=False)
    else:
        monkeypatch.setenv("DISABLE_OPENAPI_DOCS", value)
    async with _http(create_app(configure_app_logging=False)) as http:
        statuses = [(await http.get(path)).status_code for path in DOCS_PATHS]
    assert statuses == [expected_status] * len(DOCS_PATHS)


# ---------------------------------------------------------------------------
# 2. PostgreSQL readiness
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_postgres_engine_uses_psycopg_pre_ping_and_connect_timeout(
    monkeypatch: pytest.MonkeyPatch, scheme: str
) -> None:
    captured: dict[str, Any] = {}
    real_create_engine = session_module.create_engine

    def _spy(url: str, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return real_create_engine(url, **kwargs)

    monkeypatch.setattr(session_module, "create_engine", _spy)
    engine = create_db_engine(f"{scheme}://user:pw@db.internal:5432/tribunal")
    assert (engine.dialect.name, engine.dialect.driver) == ("postgresql", "psycopg")
    assert captured["pool_pre_ping"] is True
    assert captured["connect_args"] == {"connect_timeout": 10}


def _with_nul(sheet: dict[str, Any], path: tuple[str | int, ...]) -> dict[str, Any]:
    target: Any = sheet
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = f"{target[path[-1]]}\x00"
    return sheet


@pytest.mark.parametrize(
    "path",
    [
        ("case_id",),
        ("title",),
        ("source_scope",),
        ("defendant",),
        ("deceased_or_subject",),
        ("act",),
        ("question",),
        ("type_of_judgment",),
        ("note_to_judges",),
        ("allowed_verdicts", 0),
        ("agreed_facts", 0, "id"),
        ("agreed_facts", 0, "text"),
        ("open_questions", 0, "topic"),
        ("open_questions", 0, "question"),
        ("evidence_rules", 0),
        ("disallowed_sources", 0),
    ],
    ids=lambda path: ".".join(map(str, path)),
)
async def test_nul_in_any_charge_sheet_text_returns_422(
    assets: AssetBundle, memory_db: sessionmaker[Session], path: tuple[str | int, ...]
) -> None:
    sheet = assets.canonical_case.data.model_dump(mode="json")
    sheet["type_of_judgment"] = sheet["type_of_judgment"] or "Moral"
    sheet["note_to_judges"] = sheet["note_to_judges"] or "Note"
    sheet["open_questions"] = [{"topic": "Topic", "question": "Question?"}]
    sheet["evidence_rules"] = ["Rule"]
    sheet["disallowed_sources"] = ["Source"]

    app = _app(assets, memory_db)
    async with app.router.lifespan_context(app), _http(app) as http:
        response = await http.post("/api/runs", json={"charge_sheet": _with_nul(sheet, path)})
    assert response.status_code == 422
    locations = [tuple(error["loc"]) for error in response.json()["detail"]]
    # Plain string lists are reported on the list, everything else on the exact field.
    expected = ("body", "charge_sheet", *path)
    assert any(loc == expected[: len(loc)] and len(loc) >= 3 for loc in locations)
    with session_scope(memory_db) as session:
        assert list_runs(session) == []


def test_spend_summary_sums_run_day_and_lifetime_exactly(
    assets: AssetBundle, memory_db: sessionmaker[Session]
) -> None:
    now = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)
    day_start = now.replace(hour=0)
    budget = BudgetConfig(
        max_run_cost_usd=0.3, daily_system_cap_usd=1.0, lifetime_system_cap_usd=4.0, alert_pct=80
    )
    with session_scope(memory_db) as session:
        empty = get_spend_summary(session, budget, run_id="none", now_utc=now)
        spends = (empty.run_spend_usd, empty.daily_spend_usd, empty.lifetime_spend_usd)
        assert spends == (0.0, 0.0, 0.0)

        case = get_or_create_case(session, assets.canonical_case.data)
        run_a = create_run(session, case.id).id
        run_b = create_run(session, case.id).id
        entries = [
            (run_a, 0.1, day_start - timedelta(microseconds=1)),  # Yesterday
            (run_a, 0.1, day_start),
            (run_a, 0.1, now),
            (run_b, 0.0000012, now),
            (None, 0.7, day_start + timedelta(days=1)),  # Tomorrow, and outside any run
        ]
        for run_id, cost, created_at in entries:
            record_ledger_entry(
                session,
                run_id=run_id,
                role_id="jon_snow",
                role_version="v1.0",
                model_id="m",
                tokens_in=1,
                tokens_out=1,
                cost_usd=cost,
                latency_ms=1,
                status="SUCCEEDED",
                created_at=created_at,
            )
        summary = get_spend_summary(session, budget, run_id=run_a, now_utc=now)
        no_run = get_spend_summary(session, budget, now_utc=now)

    # Exact equality: binary floats give 0.1 + 0.1 + 0.1 == 0.30000000000000004.
    assert summary.run_spend_usd == 0.3
    assert summary.daily_spend_usd == 0.2000012
    assert summary.lifetime_spend_usd == 1.0000012
    assert summary.exceeded_caps == ("run",)
    assert (no_run.run_id, no_run.run_spend_usd, no_run.exceeded_caps) == (None, 0.0, ())


def test_float_noise_cannot_hide_a_reached_cap(memory_db: sessionmaker[Session]) -> None:
    # In binary floats 0.7 + 0.1 is 0.7999999999999999, just under the 80% alert at 0.8.
    budget = BudgetConfig(
        max_run_cost_usd=1.0, daily_system_cap_usd=0.8, lifetime_system_cap_usd=1.0, alert_pct=80
    )
    now = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)
    with session_scope(memory_db) as session:
        for cost in (0.7, 0.1):
            record_ledger_entry(
                session,
                run_id=None,
                role_id="jon_snow",
                role_version="v1.0",
                model_id="m",
                tokens_in=1,
                tokens_out=1,
                cost_usd=cost,
                latency_ms=1,
                status="SUCCEEDED",
                created_at=now,
            )
        summary = get_spend_summary(session, budget, now_utc=now)
    assert summary.exceeded_caps == ("daily",)
    assert summary.alert_caps == ("daily", "lifetime")


# ---------------------------------------------------------------------------
# 3. Overlapping deploys: startup recovery
# ---------------------------------------------------------------------------


def _seed_running(db: sessionmaker[Session], assets: AssetBundle, age: timedelta) -> str:
    with session_scope(db) as session:
        case = get_or_create_case(session, assets.canonical_case.data)
        run = create_run(session, case.id, preset_name="free", status="RUNNING_STAGE_1")
        run.updated_at = datetime.now(timezone.utc) - age
        return run.id


def _status(db: sessionmaker[Session], run_id: str) -> str:
    with session_scope(db) as session:
        run = get_run(session, run_id)
        assert run is not None
        return run.status


def test_recovery_skips_fresh_runs_and_fails_stale_ones(
    assets: AssetBundle, memory_db: sessionmaker[Session]
) -> None:
    orchestrator = TribunalOrchestrator(
        session_factory=memory_db,
        openrouter_client=_openrouter(assets, memory_db),
        asset_bundle=assets,
    )
    fresh = _seed_running(memory_db, assets, timedelta(seconds=150))
    stale = _seed_running(memory_db, assets, timedelta(seconds=210))

    assert orchestrator.recover_interrupted_runs() == [stale]
    assert _status(memory_db, fresh) == "RUNNING_STAGE_1"
    assert _status(memory_db, stale) == "FAILED_STAGE_1"
    assert orchestrator.recover_interrupted_runs(stale_after_seconds=0.0) == [fresh]
    assert _status(memory_db, fresh) == "FAILED_STAGE_1"


async def test_run_skipped_at_startup_is_failed_once_it_goes_stale(
    monkeypatch: pytest.MonkeyPatch, assets: AssetBundle, memory_db: sessionmaker[Session]
) -> None:
    monkeypatch.setattr(app_module, "RECOVERY_SWEEP_SECONDS", 0.01)
    run_id = _seed_running(memory_db, assets, timedelta(0))
    app = _app(assets, memory_db)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.05)
        assert _status(memory_db, run_id) == "RUNNING_STAGE_1"
        with session_scope(memory_db) as session:
            run = get_run(session, run_id)
            assert run is not None
            run.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        async with asyncio.timeout(5):
            while _status(memory_db, run_id) != "FAILED_STAGE_1":
                await asyncio.sleep(0.01)


# ---------------------------------------------------------------------------
# 4. Render Blueprint
# ---------------------------------------------------------------------------


def test_render_blueprint_wires_the_service_to_its_database() -> None:
    blueprint = yaml.safe_load((REPO_ROOT / "render.yaml").read_text(encoding="utf-8"))

    assert blueprint["databases"] == [{"name": "the-tribunal-db", "plan": "free"}]
    [service] = blueprint["services"]
    env_vars = {entry.pop("key"): entry for entry in service.pop("envVars")}
    assert service == {
        "type": "web",
        "name": "the-tribunal",
        "runtime": "python",
        "plan": "free",
        "buildCommand": "pip install .",
        "startCommand": (
            "uvicorn src.api.app:app --host 0.0.0.0 --port $PORT --workers 1 "
            "--timeout-graceful-shutdown 10"
        ),
        "healthCheckPath": "/health",
    }
    # Render needs strings here: an unquoted `true` or `1` would be a YAML boolean or integer.
    assert env_vars == {
        "PYTHON_VERSION": {"value": "3.12.9"},
        "OPENROUTER_API_KEY": {"sync": False},
        "DATABASE_URL": {
            "fromDatabase": {"name": "the-tribunal-db", "property": "connectionString"}
        },
        "TRUSTED_PROXY_HOPS": {"value": "1"},
        "DISABLE_OPENAPI_DOCS": {"value": "true"},
    }


# ---------------------------------------------------------------------------
# 5. Container image and Railway
# ---------------------------------------------------------------------------


def test_dockerfile_runs_one_worker_from_app_as_a_non_root_user() -> None:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    steps = [
        line.split(maxsplit=1)
        for line in text.replace("\\\n", " ").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert steps[0] == ["FROM", "python:3.12-slim"]
    assert ["WORKDIR", "/app"] in steps
    # The last USER applies at runtime, and it must come before CMD.
    assert steps[-2] == ["USER", "appuser"]
    assert steps[-1][0] == "CMD"
    assert json.loads(steps[-1][1]) == [
        "sh",
        "-c",
        "exec python -m uvicorn src.api.app:app --host 0.0.0.0 --port ${PORT:-8000} "
        "--workers 1 --timeout-graceful-shutdown 10",
    ]

    copied = {src for name, args in steps if name == "COPY" for src in args.split()[:-1]}
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert {"pyproject.toml", project["readme"], "src/", "assets/", "config/"} <= copied
    assert all((REPO_ROOT / src).exists() for src in copied)


def test_dockerignore_keeps_secrets_and_local_data_out_of_the_build() -> None:
    lines = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {".git", ".venv/", "**/.env", "**/.env.*", "data/", "logs/", "tests/"} <= set(lines)
    assert [line for line in lines if line.startswith("!")] == ["!.env.example"]


def test_railway_config_builds_the_dockerfile_and_checks_health() -> None:
    config = json.loads((REPO_ROOT / "railway.json").read_text(encoding="utf-8"))
    assert config == {
        "$schema": "https://railway.com/railway.schema.json",
        "build": {"builder": "DOCKERFILE", "dockerfilePath": "Dockerfile"},
        "deploy": {
            "healthcheckPath": "/health",
            "healthcheckTimeout": 120,
            "restartPolicyType": "ON_FAILURE",
        },
    }
