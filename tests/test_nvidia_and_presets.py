"""Tests for NVIDIA NIM dispatch, the Nemotron presets, and preset availability.

Everything runs offline against ``httpx.MockTransport`` and in-memory SQLite.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from src.api import create_app
from src.api.app import resolve_allow_paid_presets
from src.core.assets import AssetBundle, load_asset_bundle
from src.core.gate_b import GATE_B_CHECK_IDS
from src.core.logging import REDACTED_MARKER, redact_secrets
from src.core.openrouter import (
    NVIDIA_MIN_TEMPERATURE,
    OpenRouterClient,
    OpenRouterConfigError,
    is_paid_preset,
    preset_providers,
)
from src.core.schemas import AdvocateBrief, ModelSelection
from src.db import (
    create_db_engine,
    create_run,
    create_session_factory,
    get_or_create_case,
    init_db,
    list_ledger_entries,
    list_runs,
    session_scope,
    upsert_agent_output,
)
from src.scripts import run_benchmarks, smoke_openrouter
from src.scripts.pre_commit_check import scan_staged_entries

REPO_ROOT = Path(__file__).resolve().parents[1]
BOLT = "nvidia/nemotron-3.5-bolt-e4b"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
SUPER = "nvidia/nemotron-3.5-super-vl-120b-a12b"
NEMOTRON_PRESETS = ("nemotron_bolt", "nemotron_lightning", "nemotron_super")
PAID_PRESETS = {"economy", "frontier_judges", "diverse_panel"}
FREE_PRESETS = {"free", *NEMOTRON_PRESETS}
REASONING_KEYS = {"reasoning", "reasoning_effort", "reasoning_budget", "chat_template_kwargs"}
# The only reasoning parameter each model may receive, whichever preset calls it.
MODEL_REASONING: dict[str, dict[str, Any]] = {
    BOLT: {"chat_template_kwargs": {"enable_thinking": True}},
    LIGHTNING: {"reasoning_budget": 512},
    SUPER: {"reasoning_effort": "low"},
}
NVIDIA_KEY = "nvapi-test-key-000111222"
OPENROUTER_KEY = "sk-or-test-key-000111222"
FREE_ONLY_REASON = "Disabled in free-only deployment"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "OPENROUTER_API_KEY",
        "NVIDIA_API_KEY",
        "NVIDIA_BASE_URL",
        "ALLOW_PAID_PRESETS",
    ):
        monkeypatch.delenv(name, raising=False)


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


def _brief() -> dict[str, Any]:
    point = {"claim": "The city burned.", "fact_ids": ["F2"], "contains_prediction": False}
    return AdvocateBrief.model_validate(
        {
            "position": "Jon acted to stop further mass killing.",
            "arguments": [point, point, point],
            "strongest_point_against": "She was unarmed.",
            "rebuttal_to_strongest_point": "Waiting removed any chance to stop her.",
            "doubt": "Could a council have restrained her?",
            "closing": "The act was a tragic necessity.",
        }
    ).model_dump(mode="json")


def _reply(content: Any, **usage: Any) -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500, **usage},
        },
    )


def _transport(
    replies: Sequence[httpx.Response | Exception],
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def _handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        reply = replies[len(requests) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    return httpx.MockTransport(_handle), requests


async def _never_sleep(seconds: float) -> None:
    raise AssertionError(f"Unexpected {seconds}s wait")


def _client(
    db: sessionmaker[Session],
    assets: AssetBundle,
    transport: httpx.MockTransport | None,
    *,
    nvidia_api_key: str | None = NVIDIA_KEY,
    sleep_fn: Callable[[float], Awaitable[None]] = _never_sleep,
) -> OpenRouterClient:
    return OpenRouterClient(
        session_factory=db,
        models_config=assets.models_config.data,
        api_key=OPENROUTER_KEY,
        nvidia_api_key=nvidia_api_key,
        transport=transport,
        sleep_fn=sleep_fn,
    )


def _body(request: httpx.Request) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(request.content)
    return body


def _reasoning(request: httpx.Request) -> dict[str, Any]:
    return {key: value for key, value in _body(request).items() if key in REASONING_KEYS}


def _ledger(db: sessionmaker[Session]) -> list[tuple[str, str, str | None, float]]:
    with session_scope(db) as session:
        return [
            (row.model_id, row.status, row.error_code, row.cost_usd)
            for row in list_ledger_entries(session)
        ]


# ---------------------------------------------------------------------------
# 1. Configuration
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("preset_name", "primary", "fallback", "timeouts"),
    [
        ("nemotron_bolt", BOLT, LIGHTNING, (45, 60, 30)),
        ("nemotron_lightning", LIGHTNING, SUPER, (60, 75, 45)),
        ("nemotron_super", SUPER, LIGHTNING, (75, 90, 45)),
    ],
)
def test_nemotron_presets_use_only_nvidia_models(
    assets: AssetBundle,
    preset_name: str,
    primary: str,
    fallback: str,
    timeouts: tuple[int, int, int],
) -> None:
    preset = assets.models_config.data.presets[preset_name]
    assert preset.role_overrides == {}
    selections = (preset.advocate, preset.judge, preset.gate_b_auditor)
    for selection, timeout_s in zip(selections, timeouts, strict=True):
        assert (selection.primary, selection.fallback) == (primary, fallback)
        assert (selection.provider, selection.resolved_fallback_provider) == ("nvidia", "nvidia")
        assert selection.timeout_s == timeout_s
    assert preset_providers(preset) == ["nvidia"]
    assert not is_paid_preset(preset)


def test_paid_and_free_presets_are_told_apart_from_their_models(assets: AssetBundle) -> None:
    presets = assets.models_config.data.presets
    assert {name for name, preset in presets.items() if is_paid_preset(preset)} == PAID_PRESETS
    for name in {"free", *PAID_PRESETS}:
        assert preset_providers(presets[name]) == ["openrouter"]
    # One billed fallback is enough to make a preset paid.
    free = presets["free"]
    mixed = free.model_copy(
        update={"judge": free.judge.model_copy(update={"fallback": "vendor/billed"})}
    )
    assert is_paid_preset(mixed)


@pytest.mark.parametrize(
    "fields",
    [
        {"reasoning_budget": 512},
        {"chat_template_kwargs": {"enable_thinking": True}},
        {"fallback_reasoning_budget": 512},
        {"provider": "nvidia", "reasoning_budget": 512, "reasoning_effort": "low"},
        {"provider": "nvidia", "fallback_reasoning_budget": 5, "fallback_reasoning_effort": "low"},
        {"provider": "nvidia", "fallback_provider": "openrouter", "fallback_reasoning_budget": 5},
        {"provider": "nvidia", "reasoning_budget": 0},
        {"provider": "other"},
    ],
)
def test_reasoning_options_a_model_could_not_use_are_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ModelSelection.model_validate({"primary": "a/b", "fallback": "c/d", **fields})


# ---------------------------------------------------------------------------
# 2. NVIDIA request shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("preset_name", NEMOTRON_PRESETS)
async def test_nvidia_request_has_its_own_url_headers_and_reasoning_parameter(
    memory_db: sessionmaker[Session], assets: AssetBundle, preset_name: str
) -> None:
    # A reported cost is ignored too: the ledger must always say $0 for NVIDIA.
    transport, requests = _transport([_reply(_brief(), cost=9.9)])
    client = _client(memory_db, assets, transport)
    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, preset_name=preset_name
    )

    assert result.status == "PASSED"
    (request,) = requests
    primary = assets.models_config.data.presets[preset_name].advocate.primary
    assert str(request.url) == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {NVIDIA_KEY}"
    assert request.headers["content-type"] == "application/json"
    assert "x-title" not in request.headers
    assert "http-referer" not in request.headers

    body = _body(request)
    # NVIDIA's schemas refuse unknown fields, so the whole key set is pinned.
    base = {"model", "messages", "temperature", "max_tokens", "response_format"}
    assert set(body) == base | set(MODEL_REASONING[primary])
    assert _reasoning(request) == MODEL_REASONING[primary]
    assert (body["model"], body["temperature"], body["max_tokens"]) == (primary, 0.3, 4096)
    response_format = body["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["name"] == "AdvocateBrief"
    assert response_format["json_schema"]["schema"] == AdvocateBrief.model_json_schema()
    assert _ledger(memory_db) == [(primary, "SUCCEEDED", None, 0.0)]


async def test_nvidia_base_url_override_is_used_and_validated(
    memory_db: sessionmaker[Session], assets: AssetBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NVIDIA_BASE_URL", "http://localhost:8000/v1/")
    transport, requests = _transport([_reply(_brief())])
    client = _client(memory_db, assets, transport)
    await client.chat_completion(
        [{"role": "user", "content": "ping"}], preset_name="nemotron_super"
    )
    assert str(requests[0].url) == "http://localhost:8000/v1/chat/completions"
    # Without a known output shape there is no schema to send.
    assert _body(requests[0])["response_format"] == {"type": "json_object"}

    monkeypatch.setenv("NVIDIA_BASE_URL", "http://remote.example.com/v1")
    with pytest.raises(OpenRouterConfigError, match="NVIDIA_BASE_URL") as exc_info:
        _client(memory_db, assets, transport)
    assert exc_info.value.error_code == "INVALID_BASE_URL"


async def test_gate_b_audit_keeps_nvidia_temperature_above_zero(
    memory_db: sessionmaker[Session], assets: AssetBundle
) -> None:
    checks = [{"check_id": c, "passed": True, "detail": "Fine."} for c in GATE_B_CHECK_IDS]
    transport, requests = _transport([_reply({"checks": checks, "summary": "Fine."})])
    client = _client(memory_db, assets, transport)
    result = await client.audit_advocate(
        assets.canonical_case.data,
        assets.advocates["jon_snow"].data,
        AdvocateBrief.model_validate(_brief()),
        preset_name="nemotron_lightning",
    )
    assert result.passed
    body = _body(requests[0])
    assert body["temperature"] == NVIDIA_MIN_TEMPERATURE > 0
    assert "checks" in body["response_format"]["json_schema"]["schema"]["properties"]


# ---------------------------------------------------------------------------
# 3. Fallback, retries, and errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("preset_name", NEMOTRON_PRESETS)
async def test_fallback_receives_only_its_own_reasoning_parameter(
    memory_db: sessionmaker[Session], assets: AssetBundle, preset_name: str
) -> None:
    selection = assets.models_config.data.presets[preset_name].advocate
    transport, requests = _transport([httpx.ReadTimeout("slow"), _reply(_brief())])
    client = _client(memory_db, assets, transport)
    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, preset_name=preset_name
    )
    assert result.status == "PASSED"
    assert [_body(r)["model"] for r in requests] == [selection.primary, selection.fallback]
    assert [_reasoning(r) for r in requests] == [
        MODEL_REASONING[selection.primary],
        MODEL_REASONING[selection.fallback],
    ]
    assert _ledger(memory_db) == [
        (selection.primary, "RETRIED", "NVIDIA_TIMEOUT", 0.0),
        (selection.fallback, "SUCCEEDED", None, 0.0),
    ]


async def test_nvidia_429_waits_and_an_empty_reply_is_retried_once(
    memory_db: sessionmaker[Session], assets: AssetBundle
) -> None:
    waits: list[float] = []

    async def _record(seconds: float) -> None:
        waits.append(seconds)

    refused = httpx.Response(429, headers={"Retry-After": "1"}, json={"detail": "Too many"})
    transport, requests = _transport([refused, _reply(""), _reply(_brief())])
    client = _client(memory_db, assets, transport, sleep_fn=_record)
    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, preset_name="nemotron_bolt"
    )
    assert result.status == "PASSED"
    assert len(waits) == 1
    assert {_body(r)["model"] for r in requests} == {BOLT}
    assert _ledger(memory_db) == [
        (BOLT, "RETRIED", "HTTP_429", 0.0),
        (BOLT, "RETRIED", "EMPTY_RESPONSE_CONTENT", 0.0),
        (BOLT, "SUCCEEDED", None, 0.0),
    ]


async def test_nvidia_rejection_fails_loudly_and_names_nvidia(
    memory_db: sessionmaker[Session], assets: AssetBundle
) -> None:
    refused = httpx.Response(400, json={"title": "Bad Request", "detail": "unknown field"})
    transport, requests = _transport([refused])
    client = _client(memory_db, assets, transport)
    result = await client.call_advocate(
        assets.canonical_case.data,
        assets.advocates["jon_snow"].data,
        preset_name="nemotron_lightning",
    )
    assert (result.status, result.error_code, len(requests)) == ("FAILED", "HTTP_400", 1)
    assert result.error_message is not None
    assert "NVIDIA NIM returned HTTP 400" in result.error_message
    assert "unknown field" in result.error_message


async def test_each_provider_gets_its_own_key_and_options_across_a_mixed_fallback(
    memory_db: sessionmaker[Session], assets: AssetBundle
) -> None:
    ping = [{"role": "user", "content": "ping"}]
    transport, requests = _transport(
        [httpx.Response(503), _reply("ok", cost=0.0), httpx.Response(503), _reply("ok")]
    )
    client = _client(memory_db, assets, transport)
    await client.chat_completion(
        ping,
        model_selection=ModelSelection(
            primary=LIGHTNING,
            fallback="openrouter/free",
            provider="nvidia",
            fallback_provider="openrouter",
            reasoning_budget=64,
        ),
    )
    await client.chat_completion(
        ping,
        model_selection=ModelSelection(
            primary="openrouter/free",
            fallback=LIGHTNING,
            fallback_provider="nvidia",
            reasoning_effort="low",
        ),
    )
    keys = [r.headers["authorization"].removeprefix("Bearer ") for r in requests]
    assert keys == [NVIDIA_KEY, OPENROUTER_KEY, OPENROUTER_KEY, NVIDIA_KEY]
    assert [_reasoning(r) for r in requests] == [
        {"reasoning_budget": 64},
        {},
        {"reasoning": {"effort": "low"}},
        {},
    ]


@pytest.mark.parametrize("nvidia_api_key", [None, "", "   "])
async def test_missing_nvidia_key_fails_loudly_without_a_request(
    memory_db: sessionmaker[Session], assets: AssetBundle, nvidia_api_key: str | None
) -> None:
    transport, requests = _transport([])
    client = _client(memory_db, assets, transport, nvidia_api_key=nvidia_api_key)
    with pytest.raises(OpenRouterConfigError, match="NVIDIA_API_KEY is missing") as exc_info:
        await client.call_advocate(
            assets.canonical_case.data,
            assets.advocates["jon_snow"].data,
            preset_name="nemotron_bolt",
        )
    assert exc_info.value.error_code == "MISSING_NVIDIA_API_KEY"
    assert requests == []
    assert _ledger(memory_db) == []


def test_nvidia_keys_are_redacted_and_blocked_from_commits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = "nvapi-" + "AbCdEf0123456789_xyz"
    assert redact_secrets(f"key {token} end") == f"key {REDACTED_MARKER} end"
    monkeypatch.setenv("NVIDIA_API_KEY", "proxy-nim-secret")
    assert "proxy-nim-secret" not in redact_secrets("sent proxy-nim-secret upstream")
    violations = scan_staged_entries(["src/leak.py"], lambda _: f'KEY = "{token}"'.encode())
    assert violations == ["Potential NVIDIA API key detected in staged file: src/leak.py"]


# ---------------------------------------------------------------------------
# 4. Preset availability and the paid-preset gate
# ---------------------------------------------------------------------------


def _app(
    db: sessionmaker[Session],
    assets: AssetBundle,
    *,
    openrouter_key: str = OPENROUTER_KEY,
    nvidia_key: str = NVIDIA_KEY,
) -> FastAPI:
    # No transport: a request that got through would be a real one, so none may be started.
    client = OpenRouterClient(
        session_factory=db,
        models_config=assets.models_config.data,
        api_key=openrouter_key,
        nvidia_api_key=nvidia_key,
    )
    return create_app(
        session_factory=db,
        openrouter_client=client,
        asset_bundle=assets,
        configure_app_logging=False,
        trusted_proxy_hops=0,
    )


def _http(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _reasons(app: FastAPI) -> dict[str, str | None]:
    async with app.router.lifespan_context(app), _http(app) as http:
        presets = (await http.get("/api/models")).json()["presets"]
    for preset in presets.values():
        assert preset["available"] is (preset["unavailable_reason"] is None)
    return {name: preset["unavailable_reason"] for name, preset in presets.items()}


async def test_models_endpoint_explains_each_unavailable_preset(
    memory_db: sessionmaker[Session], assets: AssetBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    every = FREE_PRESETS | PAID_PRESETS
    assert await _reasons(_app(memory_db, assets)) == dict.fromkeys(every)

    no_nvidia = await _reasons(_app(memory_db, assets, nvidia_key=""))
    assert {n for n, reason in no_nvidia.items() if reason} == set(NEMOTRON_PRESETS)
    assert no_nvidia["nemotron_bolt"] == "NVIDIA_API_KEY not configured"

    no_openrouter = await _reasons(_app(memory_db, assets, openrouter_key=""))
    assert {n for n, reason in no_openrouter.items() if reason} == {"free", *PAID_PRESETS}
    assert no_openrouter["free"] == "OPENROUTER_API_KEY not configured"

    monkeypatch.setenv("ALLOW_PAID_PRESETS", "false")
    free_only = await _reasons(_app(memory_db, assets))
    assert free_only == {
        **dict.fromkeys(FREE_PRESETS),
        **dict.fromkeys(PAID_PRESETS, FREE_ONLY_REASON),
    }


async def test_unavailable_presets_cannot_start_a_run(
    memory_db: sessionmaker[Session], assets: AssetBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALLOW_PAID_PRESETS", "false")
    app = _app(memory_db, assets, nvidia_key="")
    sheet = assets.canonical_case.data.model_dump(mode="json")
    async with app.router.lifespan_context(app), _http(app) as http:
        for name in (*sorted(PAID_PRESETS), "nemotron_bolt"):
            response = await http.post(
                "/api/runs", json={"charge_sheet": sheet, "preset_name": name}
            )
            reason = FREE_ONLY_REASON if name in PAID_PRESETS else "NVIDIA_API_KEY not configured"
            assert response.status_code == 400
            assert response.json()["detail"] == f"Model preset {name!r} is unavailable: {reason}."
    with session_scope(memory_db) as session:
        assert list_runs(session) == []
    assert _ledger(memory_db) == []


async def test_paid_run_cannot_be_retried_once_paid_presets_are_disabled(
    memory_db: sessionmaker[Session], assets: AssetBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALLOW_PAID_PRESETS", "false")
    with session_scope(memory_db) as session:
        case = get_or_create_case(session, assets.canonical_case.data)
        run_id = create_run(
            session, case.id, preset_name="economy", status="FAILED_STAGE_1"
        ).id
        upsert_agent_output(
            session,
            run_id=run_id,
            stage="advocate",
            role_id="jon_snow",
            role_version="v1.0",
            role_sha256="0" * 64,
            model_id="seed/model",
            status="FAILED",
        )
    app = _app(memory_db, assets)
    async with app.router.lifespan_context(app), _http(app) as http:
        response = await http.post(f"/api/runs/{run_id}/retry/jon_snow")
        assert response.status_code == 400
        assert FREE_ONLY_REASON in response.json()["detail"]
    assert _ledger(memory_db) == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, True), ("", True), ("true", True), ("1", True), (" FALSE ", False), ("0", False)],
)
def test_allow_paid_presets_parsing(
    monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: bool
) -> None:
    if raw is not None:
        monkeypatch.setenv("ALLOW_PAID_PRESETS", raw)
    assert resolve_allow_paid_presets() is expected


def test_a_mistyped_paid_gate_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_PAID_PRESETS", "flase")
    with pytest.raises(ValueError, match="ALLOW_PAID_PRESETS"):
        resolve_allow_paid_presets()


# ---------------------------------------------------------------------------
# 5. UI and command-line tools
# ---------------------------------------------------------------------------


def test_ui_lists_the_free_presets_and_disables_unavailable_ones(assets: AssetBundle) -> None:
    script = (REPO_ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8")
    match = re.search(r"const FREE_PRESETS = new Set\(\[(.*?)\]\);", script, re.S)
    assert match is not None
    listed = set(re.findall(r'"(\w+)"', match.group(1)))
    presets = assets.models_config.data.presets
    assert listed == {name for name, preset in presets.items() if not is_paid_preset(preset)}
    assert "attrs: { value: name, disabled: !preset.available }" in script
    assert "${preset.unavailable_reason}" in script


def test_command_line_tools_ask_for_the_key_the_preset_needs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_KEY)
    monkeypatch.setattr(run_benchmarks, "load_dotenv", lambda: None)
    monkeypatch.setattr(smoke_openrouter, "load_dotenv", lambda: None)
    with pytest.raises(SystemExit):
        run_benchmarks.main(["order-bias", "--max-calls", "5", "--preset", "nemotron_bolt"])
    assert "NVIDIA_API_KEY is missing" in capsys.readouterr().err
    assert smoke_openrouter.main(["--preset", "nemotron_bolt"]) == 1
    assert "NVIDIA_API_KEY is missing" in capsys.readouterr().err
