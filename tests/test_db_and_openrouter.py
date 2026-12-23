"""Tests for logging redaction, SQLAlchemy persistence/budgeting, and OpenRouter client."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.core.assets import ADVOCATE_ORDER, AssetBundle, load_asset_bundle
from src.core.logging import (
    REDACTED_MARKER,
    SecretRedactionFilter,
    configure_logging,
    get_logger,
    redact_secrets,
)
from src.core.openrouter import (
    BudgetExceededError,
    CallLimitReachedError,
    OpenRouterClient,
    OpenRouterConfigError,
    resolve_model_selection,
)
from src.core.schemas import (
    AdvocateBrief,
    BudgetConfig,
    GroundedPoint,
    JudgeRuling,
    ModelSelection,
    QuestionAnalysis,
)
from src.core.text_safety import sanitize_text_for_db
from src.db import (
    AgentOutputRecord,
    CaseRecord,
    HumanJudgmentRecord,
    create_db_engine,
    create_run,
    create_session_factory,
    ensure_sqlite_directory,
    get_database_url,
    get_human_judgment,
    get_or_create_case,
    get_run,
    get_spend_summary,
    init_db,
    list_agent_outputs,
    list_ledger_entries,
    list_runs,
    normalize_database_url,
    record_ledger_entry,
    session_scope,
    update_run_status,
    upsert_agent_output,
    upsert_human_judgment,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def assets() -> AssetBundle:
    return load_asset_bundle(REPO_ROOT)


@pytest.fixture()
def memory_db() -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        engine.dispose()


def _cleanup_managed_logging() -> None:
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        if getattr(handler, "_tribunal_managed", False) is True:
            root_logger.removeHandler(handler)
            handler.close()


def _valid_advocate_payload(*, closing_words: int = 12) -> dict[str, Any]:
    closing = " ".join(["justice"] * closing_words)
    return AdvocateBrief(
        position="Jon acted to stop foreseeable mass slaughter after King's Landing fell.",
        arguments=[
            GroundedPoint(
                claim="Daenerys burned the city after surrender bells rang.",
                fact_ids=["F2"],
                contains_prediction=False,
                guess_label=None,
            ),
            GroundedPoint(
                claim="Her speech threatened further conquests in the same way.",
                fact_ids=["F4"],
                contains_prediction=True,
                guess_label="Prediction grounded in F4",
            ),
            GroundedPoint(
                claim="No lawful court existed and she refused mercy.",
                fact_ids=["F5", "F6"],
                contains_prediction=False,
                guess_label=None,
            ),
        ],
        strongest_point_against="Daenerys was unarmed and posed no immediate threat in the room.",
        rebuttal_to_strongest_point=(
            "Waiting until Drogon flew again would remove any chance to stop her."
        ),
        doubt="What if Tyrion or Sansa could have arranged a peaceful restraint first?",
        closing=closing,
    ).model_dump(mode="json")


def _valid_judge_payload(
    mandatory_questions: list[str],
    *,
    verdict: str = "NOT JUSTIFIED",
) -> dict[str, Any]:
    return JudgeRuling(
        question_analysis=[
            QuestionAnalysis(
                question=q,
                analysis="Deliberation grounded strictly in the agreed facts before the act.",
            )
            for q in mandatory_questions
        ],
        verdict=verdict,
        main_principle="Public authority and equal respect for persons bar private execution.",
        reasons=[
            GroundedPoint(
                claim="Daenerys was unarmed and not attacking Jon at the moment of the stabbing.",
                fact_ids=["F6"],
                contains_prediction=False,
                guess_label=None,
            ),
            GroundedPoint(
                claim="Further conquest remained likely given her speech, though still uncertain.",
                fact_ids=["F2", "F4"],
                contains_prediction=True,
                guess_label="Uncertain projection from F4",
            ),
        ],
        strongest_objection=(
            "With institutions collapsed and Drogon under her command, no trial existed."
        ),
        response_to_objection=(
            "Institutional collapse still does not authorize secret unilateral killing."
        ),
        doubt="Whether an immediate attack on Winterfell had already been ordered.",
    ).model_dump(mode="json")


# ---------------------------------------------------------------------------
# 1. Database URL Normalization & SQLite Directory Auto-Creation
# ---------------------------------------------------------------------------


def test_database_url_normalization_and_sqlite_directory_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (
        normalize_database_url("postgres://user:pass@db.render.internal:5432/tribunal")
        == "postgresql+psycopg://user:pass@db.render.internal:5432/tribunal"
    )
    assert (
        normalize_database_url("postgresql://user:pass@db.render.internal:5432/tribunal")
        == "postgresql+psycopg://user:pass@db.render.internal:5432/tribunal"
    )
    assert (
        normalize_database_url("POSTGRES://user:pass@host/db")
        == "postgresql+psycopg://user:pass@host/db"
    )
    assert (
        normalize_database_url("postgresql+psycopg://user:pass@host/db")
        == "postgresql+psycopg://user:pass@host/db"
    )
    assert normalize_database_url("sqlite:///./data/tribunal.db") == "sqlite:///./data/tribunal.db"

    with pytest.raises(ValueError):
        normalize_database_url("   ")

    monkeypatch.setenv("DATABASE_URL", "postgres://env_user:pw@host:5432/env_db")
    assert get_database_url() == "postgresql+psycopg://env_user:pw@host:5432/env_db"

    monkeypatch.chdir(tmp_path)
    assert not (tmp_path / "data").exists()

    # In-memory SQLite URLs must NOT create any directories.
    ensure_sqlite_directory("sqlite:///:memory:")
    ensure_sqlite_directory("sqlite:///file:memdb1?mode=memory&cache=shared")
    mem_engine = create_db_engine("sqlite:///:memory:")
    try:
        init_db(mem_engine)
    finally:
        mem_engine.dispose()
    assert list(tmp_path.iterdir()) == []

    # File-backed SQLite URL inside tmp_path auto-creates its parent data/ directory.
    db_path = tmp_path / "data" / "tribunal.db"
    file_url = f"sqlite:///{db_path.as_posix()}"
    file_engine = create_db_engine(file_url)
    try:
        init_db(file_engine)
        assert db_path.parent.is_dir()
        assert db_path.is_file()
    finally:
        file_engine.dispose()


# ---------------------------------------------------------------------------
# 2. Secret Redaction in Rotating Log File & Exception Tracebacks
# ---------------------------------------------------------------------------


def test_secret_redaction_in_log_file_and_exception_tracebacks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    env_secret = "custom-env-api-secret-918273"
    bearer_secret = "header-secret-token-445566"
    bearer_sk_secret = "sk-or-v1-bearer7766554433"
    sk_secret = "sk-or-v1-standalone9988776655"
    tb_secret = "sk-or-v1-traceback1122334455"

    monkeypatch.setenv("OPENROUTER_API_KEY", env_secret)
    assert redact_secrets("") == ""
    assert REDACTED_MARKER in redact_secrets(f"key={env_secret}")
    assert env_secret not in redact_secrets(f"key={env_secret}")

    log_path = tmp_path / "tribunal.log"
    logger_name = "tests.redaction.check"
    logger = get_logger(logger_name)
    try:
        with caplog.at_level(logging.DEBUG, logger=logger_name):
            configure_logging(
                log_file=log_path, console_level=logging.INFO, file_level=logging.DEBUG
            )
            # Re-calling configure_logging must replace managed handlers without clobbering caplog.
            configure_logging(
                log_file=log_path, console_level=logging.INFO, file_level=logging.DEBUG
            )

            logger.info("Using OPENROUTER_API_KEY=%s", env_secret)
            logger.info("Header Authorization: Bearer %s", bearer_secret)
            logger.info("Auth Header Authorization: Bearer %s", bearer_sk_secret)
            logger.warning("Standalone token: %s", sk_secret)

            try:
                raise RuntimeError(
                    f"Upstream failed with Authorization: Bearer {tb_secret} and key={env_secret}"
                )
            except RuntimeError:
                logger.error("Call failed with secret traceback %s", sk_secret, exc_info=True)

            assert len(caplog.records) == 5
    finally:
        for flt in list(logger.filters):
            if isinstance(flt, SecretRedactionFilter):
                logger.removeFilter(flt)
        _cleanup_managed_logging()

    log_contents = log_path.read_text(encoding="utf-8")
    for raw_secret in (env_secret, bearer_secret, bearer_sk_secret, sk_secret, tb_secret):
        assert raw_secret not in log_contents
    assert log_contents.count(REDACTED_MARKER) >= 6
    assert "Traceback (most recent call last):" in log_contents
    assert "RuntimeError:" in log_contents
    assert os.environ["OPENROUTER_API_KEY"] == env_secret


# ---------------------------------------------------------------------------
# 3. ORM CRUD & Decimal-Exact get_spend_summary
# ---------------------------------------------------------------------------


def test_orm_crud_dedup_uniqueness_and_spend_summary(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data

    with session_scope(memory_db) as session:
        # CaseRecord deduplication by canonical SHA-256
        c1 = get_or_create_case(session, case)
        c2 = get_or_create_case(session, case.model_copy(deep=True))
        assert c1.id == c2.id
        assert c1.case_sha256 == assets.canonical_case.sha256

        modified_case = case.model_copy(update={"case_id": "TRB-CUSTOM-002"})
        c3 = get_or_create_case(session, modified_case)
        assert c3.id != c1.id
        assert session.scalar(select(func.count()).select_from(CaseRecord)) == 2

        # RunRecord CRUD
        t0 = datetime(2026, 12, 18, 9, 0, 0, tzinfo=timezone.utc)
        run_a = create_run(session, c1.id, preset_name="economy", gate_b_enabled=True)
        run_a.created_at = t0
        run_b = create_run(
            session,
            c1.id,
            preset_name="frontier_judges",
            gate_b_enabled=False,
            simulate_failure_role="judge_b_mill",
        )
        run_b.created_at = t0 + timedelta(minutes=5)
        session.flush()

        assert get_run(session, run_a.id) is not None
        assert get_run(session, "nonexistent-run-id") is None

        runs = list_runs(session)
        assert [r.id for r in runs] == [run_b.id, run_a.id]

        updated = update_run_status(session, run_a.id, "RUNNING_STAGE_1")
        assert updated.status == "RUNNING_STAGE_1"
        with pytest.raises(ValueError):
            update_run_status(session, "nonexistent-run-id", "FAILED_STAGE_1")

        # AgentOutputRecord upsert & UniqueConstraint(run_id, role_id)
        out_1 = upsert_agent_output(
            session,
            run_id=run_a.id,
            stage="advocate",
            role_id=jon.role_id,
            role_version=jon.version,
            role_sha256=assets.advocates["jon_snow"].sha256,
            model_id="deepseek/deepseek-v4.1-flash-1214",
            status="FAILED",
            attempt_count=1,
            error_code="INVALID_JSON",
            error_message="First attempt failed",
        )
        out_2 = upsert_agent_output(
            session,
            run_id=run_a.id,
            stage="advocate",
            role_id=jon.role_id,
            role_version=jon.version,
            role_sha256=assets.advocates["jon_snow"].sha256,
            model_id="deepseek/deepseek-v4.1-flash-1214",
            status="PASSED",
            attempt_count=2,
            parsed_output_json=_valid_advocate_payload(),
            latency_ms=410,
        )
        assert out_2.id == out_1.id
        assert len(list_agent_outputs(session, run_a.id)) == 1
        assert out_2.status == "PASSED"
        assert out_2.attempt_count == 2

        with session.begin_nested():
            session.add(
                AgentOutputRecord(
                    run_id=run_a.id,
                    stage="advocate",
                    role_id=jon.role_id,
                    role_version=jon.version,
                    role_sha256=assets.advocates["jon_snow"].sha256,
                    model_id="deepseek/deepseek-v4.1-flash-1214",
                    status="PASSED",
                    attempt_count=1,
                )
            )
            with pytest.raises(IntegrityError):
                session.flush()

        # HumanJudgmentRecord CRUD & uniqueness per run
        assert get_human_judgment(session, run_a.id) is None
        hj1 = upsert_human_judgment(
            session,
            run_a.id,
            verdict="NOT JUSTIFIED",
            rationale="Initial human reflection.",
            most_influential_judge="judge_a_kant",
        )
        hj2 = upsert_human_judgment(
            session,
            run_a.id,
            verdict="JUSTIFIED",
            rationale="Revised human reflection.",
            most_influential_judge="judge_b_mill",
        )
        assert hj2.id == hj1.id
        assert hj2.verdict == "JUSTIFIED"
        assert session.scalar(select(func.count()).select_from(HumanJudgmentRecord)) == 1

        # get_spend_summary: UTC daily isolation, exact 80% boundary (0.12 / 0.15), and 100% cap
        now_utc = datetime(2026, 12, 18, 14, 0, 0, tzinfo=timezone.utc)
        yesterday_utc = datetime(2026, 12, 17, 23, 59, 59, tzinfo=timezone.utc)
        today_start_utc = datetime(2026, 12, 18, 0, 0, 0, tzinfo=timezone.utc)

        record_ledger_entry(
            session,
            run_id=run_a.id,
            role_id="jon_snow",
            role_version="v1.0",
            model_id="deepseek/deepseek-v4.1-flash-1214",
            tokens_in=100,
            tokens_out=50,
            cost_usd=0.05,
            latency_ms=120,
            status="SUCCEEDED",
            created_at=yesterday_utc,
        )
        record_ledger_entry(
            session,
            run_id=run_a.id,
            role_id="tyrion_lannister",
            role_version="v1.0",
            model_id="deepseek/deepseek-v4.1-flash-1214",
            tokens_in=200,
            tokens_out=80,
            cost_usd=0.07,
            latency_ms=140,
            status="SUCCEEDED",
            created_at=today_start_utc,
        )
        record_ledger_entry(
            session,
            run_id=run_b.id,
            role_id="grey_worm",
            role_version="v1.0",
            model_id="deepseek/deepseek-v4.1-flash-1214",
            tokens_in=300,
            tokens_out=90,
            cost_usd=0.10,
            latency_ms=160,
            status="SUCCEEDED",
            created_at=now_utc,
        )

        budget = BudgetConfig(
            max_run_cost_usd=0.15,
            daily_system_cap_usd=1.00,
            lifetime_system_cap_usd=4.00,
            alert_pct=80,
        )
        summary_80 = get_spend_summary(session, budget, run_id=run_a.id, now_utc=now_utc)
        assert summary_80.run_spend_usd == pytest.approx(0.12)
        assert summary_80.daily_spend_usd == pytest.approx(0.17)
        assert summary_80.lifetime_spend_usd == pytest.approx(0.22)
        assert summary_80.alert_triggered is True
        assert summary_80.alert_caps == ("run",)
        assert summary_80.cap_exceeded is False
        assert summary_80.exceeded_caps == ()

        # Push run_a to exact 100% run cap ($0.15)
        record_ledger_entry(
            session,
            run_id=run_a.id,
            role_id="daenerys_targaryen",
            role_version="v1.0",
            model_id="deepseek/deepseek-v4.1-flash-1214",
            tokens_in=150,
            tokens_out=60,
            cost_usd=0.03,
            latency_ms=110,
            status="SUCCEEDED",
            created_at=now_utc,
        )
        summary_100 = get_spend_summary(session, budget, run_id=run_a.id, now_utc=now_utc)
        assert summary_100.run_spend_usd == pytest.approx(0.15)
        assert summary_100.daily_spend_usd == pytest.approx(0.20)
        assert summary_100.lifetime_spend_usd == pytest.approx(0.25)
        assert summary_100.alert_triggered is True
        assert summary_100.cap_exceeded is True
        assert summary_100.exceeded_caps == ("run",)

        # Verify RunRecord.total_cost_usd stays synced with ledger entries
        refreshed_run_a = get_run(session, run_a.id)
        assert refreshed_run_a is not None
        assert refreshed_run_a.total_cost_usd == pytest.approx(0.15)
        assert len(list_ledger_entries(session, run_id=run_a.id)) == 3
        assert len(list_ledger_entries(session)) == 4


# ---------------------------------------------------------------------------
# Helpers for Mocked OpenRouter Tests (Zero Live Network Calls)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _CapturedRequest:
    url: str
    headers: dict[str, str]
    body: dict[str, Any]
    timeout: Any


_TransportStep = httpx.Response | BaseException | Callable[[_CapturedRequest], httpx.Response]


def _build_mock_transport(
    steps: Sequence[_TransportStep],
) -> tuple[httpx.MockTransport, list[_CapturedRequest]]:
    recorded: list[_CapturedRequest] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured = _CapturedRequest(
            url=str(request.url),
            headers={k.lower(): v for k, v in request.headers.items()},
            body=json.loads(request.content.decode("utf-8")),
            timeout=request.extensions.get("timeout"),
        )
        recorded.append(captured)
        idx = len(recorded) - 1
        if idx >= len(steps):
            raise AssertionError(
                f"Unexpected extra HTTP request #{idx + 1} for model={captured.body.get('model')!r}"
            )
        step = steps[idx]
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return step(captured)
        return step

    return httpx.MockTransport(_handler), recorded


def _ok_completion(
    content_obj: dict[str, Any] | str,
    *,
    model: str | None = None,
    prompt_tokens: int = 120,
    completion_tokens: int = 60,
    cost: float | None = 0.0025,
    omit_cost_key: bool = False,
    omit_usage: bool = False,
) -> httpx.Response:
    content_str = content_obj if isinstance(content_obj, str) else json.dumps(content_obj)
    payload: dict[str, Any] = {
        "id": "chatcmpl-mock-001",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content_str}}],
    }
    if model is not None:
        payload["model"] = model
    if not omit_usage:
        usage: dict[str, Any] = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        }
        if not omit_cost_key:
            usage["cost"] = cost
        payload["usage"] = usage
    return httpx.Response(200, json=payload)


def _error_response(status_code: int, message: str = "Upstream error") -> httpx.Response:
    return httpx.Response(status_code, json={"error": {"message": message, "code": status_code}})


def _create_run_in_db(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    *,
    preset_name: str = "economy",
) -> str:
    with session_scope(memory_db) as session:
        case_rec = get_or_create_case(session, assets.canonical_case.data)
        run_rec = create_run(session, case_rec.id, preset_name=preset_name)
        return run_rec.id


def _all_valid_briefs() -> dict[str, AdvocateBrief]:
    base = AdvocateBrief.model_validate(_valid_advocate_payload())
    return {aid: base.model_copy(deep=True) for aid in ADVOCATE_ORDER}


async def _unexpected_sleep(seconds: float) -> None:
    raise AssertionError(f"Unexpected {seconds}s backoff: only a primary HTTP 429 may wait")


def _make_client(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    transport: httpx.MockTransport,
    sleep_fn: Callable[[float], Awaitable[None]] = _unexpected_sleep,
) -> OpenRouterClient:
    return OpenRouterClient(
        session_factory=memory_db,
        models_config=assets.models_config.data,
        api_key="sk-or-test-key-000111222",
        transport=transport,
        sleep_fn=sleep_fn,
    )


# ---------------------------------------------------------------------------
# 4. Pre-Call Budget Guard (Run, Daily, Lifetime Caps & 80% Alert)
# ---------------------------------------------------------------------------


async def test_budget_guard_blocks_run_daily_and_lifetime_caps_with_zero_http_calls(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    kant = assets.judges["judge_a_kant"].data
    briefs = _all_valid_briefs()
    economy_primary = assets.models_config.data.presets["economy"].advocate.primary
    now_utc = datetime.now(timezone.utc)

    # 4a) Run cap (>= 100% of $0.15) blocks with 0 HTTP calls + BUDGET_BLOCKED row
    run_id = _create_run_in_db(memory_db, assets)
    with session_scope(memory_db) as session:
        record_ledger_entry(
            session,
            run_id=run_id,
            role_id="tyrion_lannister",
            role_version="v1.0",
            model_id=economy_primary,
            tokens_in=50,
            tokens_out=25,
            cost_usd=0.15,
            latency_ms=100,
            status="SUCCEEDED",
            created_at=now_utc,
        )

    transport, recorded = _build_mock_transport([])
    client = _make_client(memory_db, assets, transport)

    with pytest.raises(BudgetExceededError) as exc_run:
        await client.call_advocate(case, jon, preset_name="economy", run_id=run_id)
    assert exc_run.value.exceeded_caps == ("run",)
    assert len(recorded) == 0

    with session_scope(memory_db) as session:
        run_entries = list_ledger_entries(session, run_id=run_id)
        assert [e.status for e in run_entries] == ["SUCCEEDED", "BUDGET_BLOCKED"]
        assert run_entries[-1].error_code == "BUDGET_EXCEEDED"
        assert run_entries[-1].cost_usd == 0.0
        assert run_entries[-1].tokens_in == 0
        assert run_entries[-1].tokens_out == 0

    # 4b) 80% threshold ($0.12 on $0.15 run cap) logs WARNING & sets budget_alert_triggered=True
    run_alert_id = _create_run_in_db(memory_db, assets)
    with session_scope(memory_db) as session:
        record_ledger_entry(
            session,
            run_id=run_alert_id,
            role_id="tyrion_lannister",
            role_version="v1.0",
            model_id=economy_primary,
            tokens_in=50,
            tokens_out=25,
            cost_usd=0.12,
            latency_ms=100,
            status="SUCCEEDED",
            created_at=now_utc,
        )

    transport_alert, recorded_alert = _build_mock_transport(
        [_ok_completion(_valid_advocate_payload(), cost=0.01)]
    )
    client_alert = _make_client(memory_db, assets, transport_alert)
    with caplog.at_level(logging.WARNING, logger="src.core.openrouter"):
        alert_res = await client_alert.call_advocate(
            case, jon, preset_name="economy", run_id=run_alert_id
        )
    assert alert_res.status == "PASSED"
    assert alert_res.budget_alert_triggered is True
    assert len(recorded_alert) == 1
    assert any("Budget alert threshold" in rec.message for rec in caplog.records)

    # 4c) Daily system cap (>= $1.00 today UTC) blocks independently with $0 run spend
    daily_engine = create_db_engine("sqlite:///:memory:")
    init_db(daily_engine)
    daily_db = create_session_factory(daily_engine)
    try:
        fresh_daily_run = _create_run_in_db(daily_db, assets)
        with session_scope(daily_db) as session:
            record_ledger_entry(
                session,
                run_id=None,
                role_id="system",
                role_version="v1.0",
                model_id=economy_primary,
                tokens_in=1000,
                tokens_out=500,
                cost_usd=1.00,
                latency_ms=200,
                status="SUCCEEDED",
                created_at=now_utc,
            )
        transport_daily, recorded_daily = _build_mock_transport([])
        client_daily = _make_client(daily_db, assets, transport_daily)
        with pytest.raises(BudgetExceededError) as exc_daily:
            await client_daily.call_advocate(
                case, jon, preset_name="economy", run_id=fresh_daily_run
            )
        assert exc_daily.value.exceeded_caps == ("daily",)
        assert len(recorded_daily) == 0
        with session_scope(daily_db) as session:
            daily_entries = list_ledger_entries(session, run_id=fresh_daily_run)
            assert [e.status for e in daily_entries] == ["BUDGET_BLOCKED"]
    finally:
        daily_engine.dispose()

    # 4d) Lifetime cap (>= $4.00 across past UTC days) blocks independently ($0 daily, $0 run)
    life_engine = create_db_engine("sqlite:///:memory:")
    init_db(life_engine)
    life_db = create_session_factory(life_engine)
    try:
        fresh_lifetime_run = _create_run_in_db(life_db, assets)
        with session_scope(life_db) as session:
            record_ledger_entry(
                session,
                run_id=None,
                role_id="system",
                role_version="v1.0",
                model_id=economy_primary,
                tokens_in=5000,
                tokens_out=2500,
                cost_usd=4.00,
                latency_ms=300,
                status="SUCCEEDED",
                created_at=now_utc - timedelta(days=3),
            )
        transport_life, recorded_life = _build_mock_transport([])
        client_life = _make_client(life_db, assets, transport_life)
        with pytest.raises(BudgetExceededError) as exc_life:
            await client_life.call_judge(
                case, briefs, kant, preset_name="economy", run_id=fresh_lifetime_run
            )
        assert exc_life.value.exceeded_caps == ("lifetime",)
        assert len(recorded_life) == 0
        with session_scope(life_db) as session:
            life_entries = list_ledger_entries(session, run_id=fresh_lifetime_run)
            assert [e.status for e in life_entries] == ["BUDGET_BLOCKED"]
    finally:
        life_engine.dispose()


# ---------------------------------------------------------------------------
# 5. OpenRouter Contract, Model Routing & Defensive usage.cost Parsing
# ---------------------------------------------------------------------------


async def test_openrouter_contract_and_defensive_cost_parsing(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    kant = assets.judges["judge_a_kant"].data
    briefs = _all_valid_briefs()
    cfg = assets.models_config.data

    # Verify resolve_model_selection respects role_overrides and rejects unknown presets
    override_selection = ModelSelection(primary="custom/primary", fallback="custom/fallback")
    custom_cfg = cfg.model_copy(
        update={
            "presets": {
                **cfg.presets,
                "economy": cfg.presets["economy"].model_copy(
                    update={"role_overrides": {"jon_snow": override_selection}}
                ),
            }
        }
    )
    assert (
        resolve_model_selection(custom_cfg, "economy", "advocate", "jon_snow")
        == override_selection
    )
    assert (
        resolve_model_selection(custom_cfg, "economy", "advocate", "tyrion_lannister")
        == cfg.presets["economy"].advocate
    )
    with pytest.raises(OpenRouterConfigError):
        resolve_model_selection(cfg, "nonexistent_preset", "advocate", "jon_snow")

    run_id = _create_run_in_db(memory_db, assets, preset_name="frontier_judges")
    transport, recorded = _build_mock_transport(
        [
            _ok_completion(
                _valid_advocate_payload(),
                prompt_tokens=310,
                completion_tokens=145,
                cost=0.0042,
            ),
            _ok_completion(
                _valid_judge_payload(kant.mandatory_questions),
                prompt_tokens=620,
                completion_tokens=280,
                cost=0.0185,
            ),
            _ok_completion(
                _valid_advocate_payload(),
                prompt_tokens=100,
                completion_tokens=50,
                cost=None,
            ),
            _ok_completion(
                _valid_advocate_payload(),
                prompt_tokens=110,
                completion_tokens=55,
                omit_cost_key=True,
            ),
            _ok_completion(
                _valid_advocate_payload(),
                prompt_tokens=1,
                completion_tokens=1,
                cost=None,
            ),
            # The provider echoes a slug without ":free"; the requested slug still decides.
            _ok_completion(
                _valid_advocate_payload(),
                model="z-ai/glm-5.3",
                prompt_tokens=500,
                completion_tokens=500,
                cost=None,
            ),
        ]
    )
    client = _make_client(memory_db, assets, transport)

    adv_res = await client.call_advocate(case, jon, preset_name="frontier_judges", run_id=run_id)
    assert adv_res.status == "PASSED"
    assert adv_res.total_tokens_in == 310
    assert adv_res.total_tokens_out == 145
    assert adv_res.total_cost_usd == pytest.approx(0.0042)

    judge_res = await client.call_judge(
        case, briefs, kant, preset_name="frontier_judges", run_id=run_id
    )
    assert judge_res.status == "PASSED"
    assert judge_res.total_cost_usd == pytest.approx(0.0185)

    with caplog.at_level(logging.WARNING, logger="src.core.openrouter"):
        none_cost_res = await client.call_advocate(
            case, jon, preset_name="economy", run_id=run_id
        )
        missing_cost_res = await client.call_advocate(
            case, jon, preset_name="economy", run_id=run_id
        )
        tiny_cost_res = await client.call_advocate(
            case, jon, preset_name="economy", run_id=run_id
        )
        free_cost_res = await client.call_advocate(case, jon, preset_name="free", run_id=run_id)

    # Paid models without usage.cost are priced at $1/M input + $3/M output tokens.
    assert none_cost_res.status == "PASSED"
    assert none_cost_res.total_cost_usd == pytest.approx(0.00025)
    assert missing_cost_res.status == "PASSED"
    assert missing_cost_res.total_cost_usd == pytest.approx(0.000275)
    assert tiny_cost_res.total_cost_usd == pytest.approx(0.0001)
    assert free_cost_res.status == "PASSED"
    assert free_cost_res.total_cost_usd == 0.0

    cost_warnings = [rec for rec in caplog.records if "usage.cost" in rec.message]
    assert len(cost_warnings) == 4

    assert len(recorded) == 6
    adv_req, judge_req = recorded[0], recorded[1]

    for req in (adv_req, judge_req):
        assert req.url == "https://openrouter.ai/api/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer sk-or-test-key-000111222"
        assert req.headers["x-title"] == "The Tribunal"
        assert req.headers["content-type"] == "application/json"
        assert req.body["response_format"] == {"type": "json_object"}
        assert req.body["usage"] == {"include": True}

    assert adv_req.body["max_tokens"] == 4096
    assert adv_req.body["model"] == cfg.presets["frontier_judges"].advocate.primary
    assert adv_req.body["temperature"] == 0.3
    assert adv_req.timeout == {"connect": 45.0, "read": 45.0, "write": 45.0, "pool": 45.0}

    assert judge_req.body["max_tokens"] == 8192
    assert judge_req.body["model"] == cfg.presets["frontier_judges"].judge.primary
    assert judge_req.body["temperature"] == 0.1
    assert judge_req.timeout == {"connect": 60.0, "read": 60.0, "write": 60.0, "pool": 60.0}

    with session_scope(memory_db) as session:
        run_rec = get_run(session, run_id)
        assert run_rec is not None
        assert run_rec.total_cost_usd == pytest.approx(0.0227 + 0.000625)
        entries = list_ledger_entries(session, run_id=run_id)
        assert [e.cost_usd for e in entries[2:]] == pytest.approx([0.00025, 0.000275, 0.0001, 0.0])


# ---------------------------------------------------------------------------
# 6. Model Fallback Chain (429 Backoff, Immediate 503 / Timeout, Both Fail, 401)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("primary_step", "expected_error_code"),
    [
        (_error_response(503, "Service unavailable"), "HTTP_503"),
        (_error_response(502, "Bad gateway"), "HTTP_502"),
        (_error_response(504, "Gateway timeout"), "HTTP_504"),
        (httpx.ReadTimeout("Simulated read timeout"), "OPENROUTER_TIMEOUT"),
    ],
)
async def test_model_fallback_recovers_on_retryable_errors(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    primary_step: _TransportStep,
    expected_error_code: str,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    selection = assets.models_config.data.presets["economy"].advocate
    run_id = _create_run_in_db(memory_db, assets)

    transport, recorded = _build_mock_transport(
        [
            primary_step,
            _ok_completion(
                _valid_advocate_payload(), prompt_tokens=150, completion_tokens=75, cost=0.0031
            ),
        ]
    )
    client = _make_client(memory_db, assets, transport)

    result = await client.call_advocate(case, jon, preset_name="economy", run_id=run_id)
    assert result.status == "PASSED"
    assert result.model_id == selection.fallback
    assert result.attempt_count == 1
    assert result.total_cost_usd == pytest.approx(0.0031)
    assert len(recorded) == 2
    assert recorded[0].body["model"] == selection.primary
    assert recorded[1].body["model"] == selection.fallback

    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_id)
        assert len(entries) == 2
        assert [(e.model_id, e.status, e.error_code) for e in entries] == [
            (selection.primary, "RETRIED", expected_error_code),
            (selection.fallback, "SUCCEEDED", None),
        ]


def _rate_limited(
    retry_after: str | None = None, *, body: dict[str, Any] | str | None = None
) -> httpx.Response:
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    if isinstance(body, str):
        return httpx.Response(429, headers=headers, text=body)
    payload = body or {"error": {"message": "Rate limited", "code": 429}}
    return httpx.Response(429, headers=headers, json=payload)


@pytest.mark.parametrize(
    ("retry_after", "expected_ranges"),
    [
        # Positive numeric values are clamped to [0.5, 8.0], plus up to 0.75s of jitter.
        ("3", [(3.0, 3.75), (3.0, 3.75)]),
        ("0.01", [(0.5, 1.25), (0.5, 1.25)]),
        ("3600", [(8.0, 8.75), (8.0, 8.75)]),
        # Anything else falls back to 2s then 4s, plus up to 0.75s of jitter.
        (None, [(2.0, 2.75), (4.0, 4.75)]),
        ("0", [(2.0, 2.75), (4.0, 4.75)]),
        ("-5", [(2.0, 2.75), (4.0, 4.75)]),
        ("nan", [(2.0, 2.75), (4.0, 4.75)]),
        ("inf", [(2.0, 2.75), (4.0, 4.75)]),
        ("Wed, 21 Oct 2026 07:28:00 GMT", [(2.0, 2.75), (4.0, 4.75)]),
    ],
)
async def test_primary_429_waits_and_recovers_without_fallback(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    retry_after: str | None,
    expected_ranges: list[tuple[float, float]],
) -> None:
    selection = assets.models_config.data.presets["economy"].advocate
    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport(
        [
            _rate_limited(retry_after),
            _rate_limited(retry_after),
            _ok_completion(_valid_advocate_payload(), cost=0.0031),
        ]
    )
    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        # Earlier calls are already in the ledger, and nothing is held while waiting.
        assert _ledger_rows(memory_db, run_id) == [("RETRIED", "HTTP_429")] * len(sleeps)
        assert client._reservations == {}

    client = _make_client(memory_db, assets, transport, _record_sleep)
    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
    )

    assert result.status == "PASSED"
    assert result.model_id == selection.primary
    assert result.attempt_count == 1
    assert [r.body["model"] for r in recorded] == [selection.primary] * 3
    assert len(sleeps) == 2
    for slept, (low, high) in zip(sleeps, expected_ranges, strict=True):
        assert low <= slept <= high
    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_id)
        assert [(e.model_id, e.status, e.error_code, e.cost_usd) for e in entries] == [
            (selection.primary, "RETRIED", "HTTP_429", 0.0),
            (selection.primary, "RETRIED", "HTTP_429", 0.0),
            (selection.primary, "SUCCEEDED", None, 0.0031),
        ]


@pytest.mark.parametrize(
    ("fallback_step", "expected_status", "expected_error"),
    [
        (_ok_completion(_valid_advocate_payload()), "SUCCEEDED", None),
        # The fallback gets one attempt: its own 429 is final and never waits.
        (_rate_limited("1"), "FAILED", "HTTP_429"),
    ],
    ids=["fallback-succeeds", "fallback-429"],
)
async def test_three_primary_429s_fall_back_on_the_fourth_call(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    fallback_step: _TransportStep,
    expected_status: str,
    expected_error: str | None,
) -> None:
    selection = assets.models_config.data.presets["economy"].advocate
    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport([_rate_limited("1")] * 3 + [fallback_step])
    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = _make_client(memory_db, assets, transport, _record_sleep)
    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
    )

    assert result.status == ("PASSED" if expected_error is None else "FAILED")
    assert result.error_code == expected_error
    assert len(sleeps) == 2
    assert all(1.0 <= slept <= 1.75 for slept in sleeps)
    assert [r.body["model"] for r in recorded] == [selection.primary] * 3 + [selection.fallback]
    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_id)
        assert [(e.model_id, e.status, e.error_code) for e in entries] == [
            (selection.primary, "RETRIED", "HTTP_429"),
            (selection.primary, "RETRIED", "HTTP_429"),
            (selection.primary, "RETRIED", "HTTP_429"),
            (selection.fallback, expected_status, expected_error),
        ]


@pytest.mark.parametrize(("retry_after", "base_s"), [("5", 5.0), ("3600", 8.0)])
async def test_agents_throttled_together_do_not_retry_in_lockstep(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    retry_after: str,
    base_s: float,
) -> None:
    throttled: set[str] = set()

    def _handler(request: httpx.Request) -> httpx.Response:
        system = json.loads(request.content)["messages"][0]["content"]
        role_id = next(aid for aid in ADVOCATE_ORDER if f"({aid} " in system)
        if role_id not in throttled:
            throttled.add(role_id)
            return _rate_limited(retry_after)
        return _ok_completion(_valid_advocate_payload())

    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = _make_client(memory_db, assets, httpx.MockTransport(_handler), _record_sleep)
    results = await asyncio.gather(
        *(
            client.call_advocate(assets.canonical_case.data, assets.advocates[aid].data)
            for aid in ADVOCATE_ORDER
        )
    )
    assert [result.status for result in results] == ["PASSED"] * 4
    assert len(set(sleeps)) == 4
    assert all(base_s <= slept <= base_s + 0.75 for slept in sleeps)


async def test_503_after_a_429_falls_back_without_a_second_wait(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    selection = assets.models_config.data.presets["economy"].advocate
    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport(
        [
            _rate_limited("1"),
            _error_response(503, "Overloaded"),
            _ok_completion(_valid_advocate_payload()),
        ]
    )
    sleeps: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = _make_client(memory_db, assets, transport, _record_sleep)
    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
    )
    assert result.status == "PASSED"
    assert len(sleeps) == 1
    assert 1.0 <= sleeps[0] <= 1.75
    assert [r.body["model"] for r in recorded] == [
        selection.primary,
        selection.primary,
        selection.fallback,
    ]
    assert _ledger_rows(memory_db, run_id) == [
        ("RETRIED", "HTTP_429"),
        ("RETRIED", "HTTP_503"),
        ("SUCCEEDED", None),
    ]


async def test_cancellation_during_backoff_adds_no_ledger_row(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    waiting = asyncio.Event()

    async def _hang(_: float) -> None:
        waiting.set()
        await asyncio.Event().wait()

    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport([_rate_limited()])
    client = _make_client(memory_db, assets, transport, _hang)
    task = asyncio.create_task(
        client.call_advocate(
            assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
        )
    )
    await asyncio.wait_for(waiting.wait(), timeout=5.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(recorded) == 1
    assert client._reservations == {}
    assert _ledger_rows(memory_db, run_id) == [("RETRIED", "HTTP_429")]


@pytest.mark.parametrize(
    ("body", "expected_reason"),
    [
        (
            {
                "error": {
                    "message": "Provider returned error",
                    "code": 429,
                    "metadata": {"raw": "model is rate-limited\nupstream " + "x" * 200},
                }
            },
            "Provider returned error (upstream: model is rate-limited upstream xxx",
        ),
        ({"error": {"message": "Daily free limit reached"}}, "Daily free limit reached"),
        ("plain text throttle", "plain text throttle"),
    ],
    ids=["upstream-metadata", "message-only", "raw-text"],
)
async def test_429_reason_is_logged_with_secrets_redacted_before_truncation(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any] | str,
    expected_reason: str,
) -> None:
    # This key matches no sk-or pattern, so only the intact literal can be redacted. Put it
    # across the 300-character cut: truncating first would leave a readable prefix.
    secret = "proxysecret-0123456789"
    monkeypatch.setenv("OPENROUTER_API_KEY", secret)

    def _with_secret(text: str, prefix_chars: int = 0) -> str:
        return text + " " + "y" * (285 - prefix_chars - len(text) - 1) + secret

    hostile: dict[str, Any] | str
    if isinstance(body, str):
        hostile = _with_secret(body)
    elif "metadata" in body["error"]:
        prefix = len("Provider returned error (upstream: ")
        raw = _with_secret(body["error"]["metadata"]["raw"], prefix)
        hostile = {"error": {**body["error"], "metadata": {"raw": raw}}}
    else:
        hostile = {"error": {"message": _with_secret(body["error"]["message"])}}

    async def _no_wait(_: float) -> None:
        return None

    run_id = _create_run_in_db(memory_db, assets)
    transport, _ = _build_mock_transport(
        [_rate_limited(body=hostile), _ok_completion(_valid_advocate_payload())]
    )
    client = _make_client(memory_db, assets, transport, _no_wait)
    with caplog.at_level(logging.WARNING, logger="src.core.openrouter"):
        result = await client.call_advocate(
            assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
        )
    assert result.status == "PASSED"
    reasons = [r.getMessage() for r in caplog.records if "reason:" in r.getMessage()]
    assert len(reasons) == 1
    assert expected_reason in reasons[0]
    assert "\n" not in reasons[0]
    assert "proxysecret" not in caplog.text


async def test_model_fallback_both_failing_and_non_retryable_401(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    selection = assets.models_config.data.presets["economy"].advocate

    # Both primary and fallback fail -> RETRIED + FAILED, loud FAILED result
    run_both_fail = _create_run_in_db(memory_db, assets)
    transport_fail, recorded_fail = _build_mock_transport(
        [
            _error_response(503, "Primary down"),
            _error_response(502, "Fallback bad gateway"),
        ]
    )
    client_fail = _make_client(memory_db, assets, transport_fail)
    res_fail = await client_fail.call_advocate(
        case, jon, preset_name="economy", run_id=run_both_fail
    )
    assert res_fail.status == "FAILED"
    assert res_fail.parsed_output is None
    assert res_fail.error_code == "HTTP_502"
    assert res_fail.error_message is not None
    assert len(recorded_fail) == 2
    assert [r.body["model"] for r in recorded_fail] == [selection.primary, selection.fallback]

    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_both_fail)
        assert [(e.model_id, e.status, e.error_code) for e in entries] == [
            (selection.primary, "RETRIED", "HTTP_503"),
            (selection.fallback, "FAILED", "HTTP_502"),
        ]

    # Non-retryable HTTP 401 -> immediate FAILED, ZERO fallback call
    run_401 = _create_run_in_db(memory_db, assets)
    transport_401, recorded_401 = _build_mock_transport(
        [_error_response(401, "Invalid API key")]
    )
    client_401 = _make_client(memory_db, assets, transport_401)
    res_401 = await client_401.call_advocate(case, jon, preset_name="economy", run_id=run_401)
    assert res_401.status == "FAILED"
    assert res_401.parsed_output is None
    assert res_401.error_code == "HTTP_401"
    assert len(recorded_401) == 1
    assert recorded_401[0].body["model"] == selection.primary

    with session_scope(memory_db) as session:
        entries_401 = list_ledger_entries(session, run_id=run_401)
        assert [(e.model_id, e.status, e.error_code) for e in entries_401] == [
            (selection.primary, "FAILED", "HTTP_401"),
        ]


# ---------------------------------------------------------------------------
# 7. Bounded Gate A Validation Retry (max_retries = 2) for Advocate & Judge
# ---------------------------------------------------------------------------


async def test_gate_a_retry_recovers_without_echoing_invalid_assistant_text(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    arendt = assets.judges["judge_c_arendt"].data
    briefs = _all_valid_briefs()

    # Advocate recovery on attempt 2
    bad_adv = _valid_advocate_payload()
    bad_adv["position"] = "CANARY_INVALID_ADVOCATE_ECHO_991 sentence one. Sentence two."
    bad_adv["closing"] = " ".join(["word"] * 125)

    adv_run = _create_run_in_db(memory_db, assets)
    adv_transport, adv_recorded = _build_mock_transport(
        [
            _ok_completion(bad_adv, prompt_tokens=100, completion_tokens=50, cost=0.0010),
            _ok_completion(
                _valid_advocate_payload(), prompt_tokens=120, completion_tokens=60, cost=0.0015
            ),
        ]
    )
    adv_client = _make_client(memory_db, assets, adv_transport)
    adv_res = await adv_client.call_advocate(case, jon, preset_name="economy", run_id=adv_run)
    assert adv_res.status == "PASSED"
    assert adv_res.attempt_count == 2
    assert adv_res.parsed_output is not None
    assert adv_res.total_cost_usd == pytest.approx(0.0025)

    assert len(adv_recorded) == 2
    retry_msgs_adv = adv_recorded[1].body["messages"]
    assert len(retry_msgs_adv) == 3
    assert all(m["role"] != "assistant" for m in retry_msgs_adv)
    assert retry_msgs_adv[2]["role"] == "user"
    retry_text_adv = retry_msgs_adv[2]["content"]
    assert "CANARY_INVALID_ADVOCATE_ECHO_991" not in json.dumps(retry_msgs_adv)
    assert "- [POSITION_SENTENCE_COUNT] position:" in retry_text_adv
    assert "- [CLOSING_WORD_LIMIT] closing:" in retry_text_adv

    # Judge recovery on attempt 2
    bad_judge = _valid_judge_payload(arendt.mandatory_questions)
    bad_judge["strongest_objection"] = "CANARY_INVALID_JUDGE_ECHO_773 invokes the banality of evil."

    judge_run = _create_run_in_db(memory_db, assets)
    judge_transport, judge_recorded = _build_mock_transport(
        [
            _ok_completion(bad_judge, prompt_tokens=200, completion_tokens=90, cost=0.0020),
            _ok_completion(
                _valid_judge_payload(arendt.mandatory_questions),
                prompt_tokens=210,
                completion_tokens=95,
                cost=0.0022,
            ),
        ]
    )
    judge_client = _make_client(memory_db, assets, judge_transport)
    judge_res = await judge_client.call_judge(
        case, briefs, arendt, preset_name="economy", run_id=judge_run
    )
    assert judge_res.status == "PASSED"
    assert judge_res.attempt_count == 2
    assert judge_res.parsed_output is not None

    assert len(judge_recorded) == 2
    retry_msgs_judge = judge_recorded[1].body["messages"]
    assert len(retry_msgs_judge) == 3
    assert all(m["role"] != "assistant" for m in retry_msgs_judge)
    assert "CANARY_INVALID_JUDGE_ECHO_773" not in json.dumps(retry_msgs_judge)
    assert "- [BANNED_PHRASE] strongest_objection:" in retry_msgs_judge[2]["content"]


async def test_gate_a_retry_exhaustion_after_two_retries_for_advocate_and_judge(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    mill = assets.judges["judge_b_mill"].data
    briefs = _all_valid_briefs()

    bad_adv = _valid_advocate_payload()
    bad_adv["arguments"][0]["fact_ids"] = ["F99"]

    adv_run = _create_run_in_db(memory_db, assets)
    adv_transport, adv_recorded = _build_mock_transport(
        [
            _ok_completion(bad_adv, cost=0.0010),
            _ok_completion(bad_adv, cost=0.0011),
            _ok_completion(bad_adv, cost=0.0012),
        ]
    )
    adv_client = _make_client(memory_db, assets, adv_transport)
    adv_res = await adv_client.call_advocate(
        case, jon, preset_name="economy", run_id=adv_run, max_retries=2
    )
    assert len(adv_recorded) == 3
    assert adv_res.status == "FAILED"
    assert adv_res.attempt_count == 3
    assert adv_res.parsed_output is None
    assert adv_res.gate_a_result is not None
    assert adv_res.gate_a_result.passed is False
    assert adv_res.error_code == "INVALID_FACT_ID"
    assert adv_res.error_message is not None and "INVALID_FACT_ID" in adv_res.error_message

    with session_scope(memory_db) as session:
        adv_entries = list_ledger_entries(session, run_id=adv_run)
        assert [e.status for e in adv_entries] == ["RETRIED", "RETRIED", "FAILED"]
        adv_run_rec = get_run(session, adv_run)
        assert adv_run_rec is not None
        assert adv_run_rec.total_cost_usd == pytest.approx(0.0033)

    bad_mill = _valid_judge_payload(mill.mandatory_questions)
    bad_mill["doubt"] = "If likelihood falls below 90%, the verdict flips."

    judge_run = _create_run_in_db(memory_db, assets)
    judge_transport, judge_recorded = _build_mock_transport(
        [
            _ok_completion(bad_mill, cost=0.0020),
            _ok_completion(bad_mill, cost=0.0021),
            _ok_completion(bad_mill, cost=0.0022),
        ]
    )
    judge_client = _make_client(memory_db, assets, judge_transport)
    judge_res = await judge_client.call_judge(
        case, briefs, mill, preset_name="economy", run_id=judge_run, max_retries=2
    )
    assert len(judge_recorded) == 3
    assert judge_res.status == "FAILED"
    assert judge_res.attempt_count == 3
    assert judge_res.parsed_output is None
    assert judge_res.gate_a_result is not None
    assert judge_res.gate_a_result.passed is False
    assert judge_res.error_code == "FABRICATED_NUMERIC_PROBABILITY"

    with session_scope(memory_db) as session:
        judge_entries = list_ledger_entries(session, run_id=judge_run)
        assert [e.status for e in judge_entries] == ["RETRIED", "RETRIED", "FAILED"]
        judge_run_rec = get_run(session, judge_run)
        assert judge_run_rec is not None
        assert judge_run_rec.total_cost_usd == pytest.approx(0.0063)


# ---------------------------------------------------------------------------
# 8. Explicit 1-to-1 Ledger Accuracy Across Fallback + Gate A Retry
# ---------------------------------------------------------------------------


async def test_explicit_one_to_one_ledger_accuracy_combined_fallback_and_gate_a_retry(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    selection = assets.models_config.data.presets["economy"].advocate
    run_id = _create_run_in_db(memory_db, assets)

    gate_a_failing_brief = _valid_advocate_payload(closing_words=125)
    gate_a_passing_brief = _valid_advocate_payload(closing_words=20)

    transport, recorded = _build_mock_transport(
        [
            # HTTP Call 1: Attempt 1 primary -> HTTP 503
            _error_response(503, "Primary overloaded"),
            # HTTP Call 2: Attempt 1 fallback -> HTTP 200 failing Gate A
            _ok_completion(
                gate_a_failing_brief,
                prompt_tokens=110,
                completion_tokens=70,
                cost=0.0021,
            ),
            # HTTP Call 3: Attempt 2 primary -> HTTP 200 passing Gate A
            _ok_completion(
                gate_a_passing_brief,
                prompt_tokens=130,
                completion_tokens=85,
                cost=0.0034,
            ),
        ]
    )
    client = _make_client(memory_db, assets, transport)

    result = await client.call_advocate(
        case, jon, preset_name="economy", run_id=run_id, max_retries=2
    )

    exact_http_calls_made = len(recorded)
    assert exact_http_calls_made == 3
    assert [req.body["model"] for req in recorded] == [
        selection.primary,
        selection.fallback,
        selection.primary,
    ]
    assert result.status == "PASSED"
    assert result.attempt_count == 2
    assert result.model_id == selection.primary
    assert result.total_tokens_in == 240
    assert result.total_tokens_out == 155
    assert result.total_cost_usd == pytest.approx(0.0055)

    with session_scope(memory_db) as session:
        ledger_entries = list_ledger_entries(session, run_id=run_id)
        assert len(ledger_entries) == exact_http_calls_made
        assert [e.status for e in ledger_entries] == ["RETRIED", "RETRIED", "SUCCEEDED"]
        assert [e.model_id for e in ledger_entries] == [
            selection.primary,
            selection.fallback,
            selection.primary,
        ]
        assert [e.error_code for e in ledger_entries] == [
            "HTTP_503",
            "CLOSING_WORD_LIMIT",
            None,
        ]
        assert [e.tokens_in for e in ledger_entries] == [0, 110, 130]
        assert [e.tokens_out for e in ledger_entries] == [0, 70, 85]
        assert [e.cost_usd for e in ledger_entries] == [
            pytest.approx(0.0),
            pytest.approx(0.0021),
            pytest.approx(0.0034),
        ]

        run_rec = get_run(session, run_id)
        assert run_rec is not None
        assert sum(e.cost_usd for e in ledger_entries) == pytest.approx(run_rec.total_cost_usd)
        assert run_rec.total_cost_usd == pytest.approx(0.0055)


# ---------------------------------------------------------------------------
# 9. Free-Tier Reasoning Effort, Base URL Override, Actual Model & on_status
# ---------------------------------------------------------------------------


async def test_reasoning_effort_payload_for_free_preset_and_omitted_when_none(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    kant = assets.judges["judge_a_kant"].data
    briefs = _all_valid_briefs()
    run_id = _create_run_in_db(memory_db, assets, preset_name="free")

    transport, recorded = _build_mock_transport(
        [
            _ok_completion(_valid_judge_payload(kant.mandatory_questions), cost=0.0),
            _ok_completion(_valid_advocate_payload(), cost=0.0),
        ]
        * 4
    )
    client = _make_client(memory_db, assets, transport)

    judge_res = await client.call_judge(case, briefs, kant, preset_name="free", run_id=run_id)
    adv_res = await client.call_advocate(case, jon, preset_name="free", run_id=run_id)

    assert judge_res.status == "PASSED"
    assert adv_res.status == "PASSED"
    assert len(recorded) == 2
    for req, max_tokens in zip(recorded, (8192, 4096), strict=True):
        assert req.body["model"] == "openrouter/free"
        assert req.body["reasoning"] == {"effort": "low"}
        assert req.body["max_tokens"] == max_tokens
        assert req.timeout == {"connect": 75.0, "read": 75.0, "write": 75.0, "pool": 75.0}

    # Both versions send the same effort; a preset that sets none sends no reasoning object.
    expected: dict[str, dict[str, str] | None] = {
        "economy": {"effort": "low"},
        "diverse_panel": {"effort": "low"},
        "frontier_judges": None,
    }
    for preset_name, reasoning in expected.items():
        await client.call_judge(case, briefs, kant, preset_name=preset_name, run_id=run_id)
        await client.call_advocate(case, jon, preset_name=preset_name, run_id=run_id)
        assert [req.body.get("reasoning") for req in recorded[-2:]] == [reasoning] * 2
    assert len(recorded) == 8
    assert all("reasoning" not in req.body for req in recorded[-2:])


async def test_preset_timeout_overrides_the_stage_default_on_every_call_path(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    brief = _all_valid_briefs()["jon_snow"]
    transport, recorded = _build_mock_transport(
        [_ok_completion(_valid_advocate_payload(), cost=0.0)] * 5
    )
    client = _make_client(memory_db, assets, transport)
    ping = [{"role": "user", "content": "ping"}]

    await client.audit_advocate(case, jon, brief, preset_name="free")
    await client.audit_advocate(case, jon, brief, preset_name="economy")
    await client.chat_completion(ping, preset_name="free", stage="judge")
    await client.chat_completion(ping, preset_name="frontier_judges", stage="judge")
    # An explicit argument still wins over the preset.
    await client.chat_completion(ping, preset_name="free", stage="judge", timeout_s=5.0)

    assert [req.timeout["read"] for req in recorded] == [60.0, 60.0, 75.0, 60.0, 5.0]


@pytest.mark.parametrize("timeout_s", [0, -1, 121])
def test_model_selection_rejects_timeouts_outside_the_recovery_window(timeout_s: float) -> None:
    with pytest.raises(ValidationError):
        ModelSelection(primary="a/b", fallback="c/d", timeout_s=timeout_s)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (
            {"reasoning_effort": "low", "reasoning_max_tokens": 1500, "max_tokens": 6144},
            "mutually exclusive",
        ),
        ({"reasoning_max_tokens": 1500}, "needs a larger max_tokens"),
        ({"reasoning_max_tokens": 6144, "max_tokens": 6144}, "needs a larger max_tokens"),
        ({"max_tokens": 0}, "greater than 0"),
    ],
)
def test_model_selection_rejects_conflicting_token_settings(
    fields: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        ModelSelection(primary="a/b", fallback="c/d", **fields)


async def test_configured_token_limits_reach_the_request_with_one_reasoning_control(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    pair = {"primary": "a/b", "fallback": "c/d"}
    transport, recorded = _build_mock_transport([_ok_completion("pong", cost=0.0)] * 4)
    client = _make_client(memory_db, assets, transport)
    ping = [{"role": "user", "content": "ping"}]
    budgeted = ModelSelection(**pair, max_tokens=6144, reasoning_max_tokens=1500)
    for selection in (
        budgeted,
        ModelSelection(**pair, max_tokens=5000, reasoning_effort="low"),
        ModelSelection(**pair),
    ):
        await client.chat_completion(ping, model_selection=selection, stage="gate_b_auditor")
    # A client-wide override still wins over the config file.
    client.max_tokens = 99
    await client.chat_completion(ping, model_selection=budgeted, stage="gate_b_auditor")

    assert [(r.body["max_tokens"], r.body.get("reasoning")) for r in recorded] == [
        (6144, {"max_tokens": 1500}),
        (5000, {"effort": "low"}),
        (6144, None),
        (99, {"max_tokens": 1500}),
    ]


def test_openrouter_base_url_env_override_and_validation(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_BASE_URL", "http://localhost:11434/v1/")
    client_v1 = OpenRouterClient(
        session_factory=memory_db,
        models_config=assets.models_config.data,
        api_key="sk-or-test-key",
    )
    assert client_v1.completions_url == "http://localhost:11434/v1/chat/completions"
    assert client_v1.base_url == "http://localhost:11434/v1"

    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://proxy.example.com/api/v1/chat/completions/")
    client_full = OpenRouterClient(
        session_factory=memory_db,
        models_config=assets.models_config.data,
        api_key="sk-or-test-key",
    )
    assert client_full.completions_url == "https://proxy.example.com/api/v1/chat/completions"
    assert client_full.base_url == "https://proxy.example.com/api/v1"

    for invalid_url in (
        "ftp://bad.example.com/v1",
        "not-a-url",
        "https:///missing-host",
        "http://proxy.example.com/v1",
        "http://169.254.169.254/latest",
        "http://localhost.evil.example/v1",
        "https://user:hunter2@proxy.example.com/v1",
        "https://proxy.example.com/v1?key=hunter2",
        "https://proxy.example.com/v1#hunter2",
        "https://proxy.example.com:notaport/v1",
    ):
        monkeypatch.setenv("OPENROUTER_BASE_URL", invalid_url)
        with pytest.raises(OpenRouterConfigError) as exc_info:
            OpenRouterClient(
                session_factory=memory_db,
                models_config=assets.models_config.data,
                api_key="sk-or-test-key",
            )
        assert exc_info.value.error_code == "INVALID_BASE_URL"
        assert "hunter2" not in str(exc_info.value)

    for loopback_url in ("http://127.0.0.1:8080/v1", "http://[::1]:8080/v1"):
        monkeypatch.setenv("OPENROUTER_BASE_URL", loopback_url)
        loopback_client = OpenRouterClient(
            session_factory=memory_db,
            models_config=assets.models_config.data,
            api_key="sk-or-test-key",
        )
        assert loopback_client.base_url == loopback_url


async def test_actual_returned_model_recorded_in_ledger_and_result(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    run_id = _create_run_in_db(memory_db, assets, preset_name="free")
    returned_model = "meta-llama/llama-4-scout:free"

    transport, _ = _build_mock_transport(
        [
            _error_response(503, "Primary busy"),
            _ok_completion(
                _valid_advocate_payload(),
                model=returned_model,
                prompt_tokens=140,
                completion_tokens=70,
                cost=0.0,
            ),
            _ok_completion(
                _valid_advocate_payload(),
                model=returned_model,
                prompt_tokens=90,
                completion_tokens=45,
                cost=0.0,
            ),
        ]
    )
    client = _make_client(memory_db, assets, transport)

    res = await client.call_advocate(case, jon, preset_name="free", run_id=run_id)
    assert res.status == "PASSED"
    assert res.model_id == returned_model

    raw = await client.chat_completion(
        [{"role": "user", "content": "ping"}],
        preset_name="free",
        stage="advocate",
        role_id="jon_snow",
        run_id=run_id,
    )
    assert raw.model_id == returned_model

    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_id)
        assert [(e.model_id, e.status) for e in entries] == [
            ("openrouter/free", "RETRIED"),
            (returned_model, "SUCCEEDED"),
            (returned_model, "SUCCEEDED"),
        ]


async def test_on_status_emits_expected_sequence_across_gate_a_retry(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    run_id = _create_run_in_db(memory_db, assets, preset_name="economy")
    events: list[tuple[str, int]] = []

    async def _record_status(status: str, attempt: int) -> None:
        events.append((status, attempt))

    transport, _ = _build_mock_transport(
        [
            _ok_completion(_valid_advocate_payload(closing_words=125), cost=0.001),
            _ok_completion(_valid_advocate_payload(closing_words=12), cost=0.001),
        ]
    )
    client = _make_client(memory_db, assets, transport)
    await client.aclose()

    result = await client.call_advocate(
        case,
        jon,
        preset_name="economy",
        run_id=run_id,
        on_status=_record_status,
    )
    assert result.status == "PASSED"
    assert result.attempt_count == 2
    assert events == [
        ("RUNNING", 1),
        ("VALIDATING", 1),
        ("RETRYING", 1),
        ("RUNNING", 2),
        ("VALIDATING", 2),
    ]


# ---------------------------------------------------------------------------
# 10. One HTTP Call == One Ledger Row Under Hostile Output, Errors & Cancellation
# ---------------------------------------------------------------------------


def _ledger_rows(memory_db: sessionmaker[Session], run_id: str) -> list[tuple[str, str | None]]:
    with session_scope(memory_db) as session:
        return [(e.status, e.error_code) for e in list_ledger_entries(session, run_id=run_id)]


@pytest.mark.parametrize(
    "hostile_output",
    ['{"position": ' + "9" * 5000 + "}", "[" * 100_000],
    ids=["5000-digit-int", "deep-nesting"],
)
async def test_unparseable_model_output_is_invalid_json_with_one_row_per_call(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    hostile_output: str,
) -> None:
    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport([_ok_completion(hostile_output)] * 3)
    client = _make_client(memory_db, assets, transport)

    result = await client.call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
    )
    assert result.status == "FAILED"
    assert result.error_code == "INVALID_JSON"
    assert len(recorded) == 3
    assert _ledger_rows(memory_db, run_id) == [
        ("RETRIED", "INVALID_JSON"),
        ("RETRIED", "INVALID_JSON"),
        ("FAILED", "INVALID_JSON"),
    ]


async def test_status_callback_errors_never_abort_a_billed_call(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    def _broken_callback(status: str, attempt: int) -> None:
        raise RuntimeError(f"cannot report {status} {attempt}")

    run_id = _create_run_in_db(memory_db, assets)
    transport, _ = _build_mock_transport([_ok_completion(_valid_advocate_payload())])
    result = await _make_client(memory_db, assets, transport).call_advocate(
        assets.canonical_case.data,
        assets.advocates["jon_snow"].data,
        run_id=run_id,
        on_status=_broken_callback,
    )
    assert result.status == "PASSED"
    assert _ledger_rows(memory_db, run_id) == [("SUCCEEDED", None)]


async def test_non_transport_request_error_fails_loudly_with_one_row(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport([httpx.DecodingError("corrupt gzip body")])
    result = await _make_client(memory_db, assets, transport).call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
    )
    assert result.status == "FAILED"
    assert result.error_code == "OPENROUTER_TRANSPORT_ERROR"
    assert len(recorded) == 1
    assert _ledger_rows(memory_db, run_id) == [("FAILED", "OPENROUTER_TRANSPORT_ERROR")]


@pytest.mark.parametrize("second_reply_empty", [False, True], ids=["recovers", "fails-loudly"])
async def test_empty_primary_reply_is_retried_once_on_the_primary_and_never_falls_back(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    second_reply_empty: bool,
) -> None:
    primary = assets.models_config.data.presets["free"].advocate.primary
    run_id = _create_run_in_db(memory_db, assets, preset_name="free")
    second = _ok_completion(
        "  " if second_reply_empty else _valid_advocate_payload(),
        model="vendor/second:free",
        prompt_tokens=120,
        completion_tokens=60,
        cost=0.001,
    )
    # The third reply would pass, so a client that retried again would hide the failure.
    transport, recorded = _build_mock_transport(
        [
            _ok_completion(
                "", model="vendor/first:free", prompt_tokens=100, completion_tokens=4096, cost=0.002
            ),
            second,
            _ok_completion(_valid_advocate_payload(), cost=0.0),
        ]
    )
    result = await _make_client(memory_db, assets, transport).call_advocate(
        assets.canonical_case.data,
        assets.advocates["jon_snow"].data,
        preset_name="free",
        run_id=run_id,
    )

    expected_error = "EMPTY_RESPONSE_CONTENT" if second_reply_empty else None
    assert result.status == ("FAILED" if second_reply_empty else "PASSED")
    assert result.error_code == expected_error
    assert (result.parsed_output is None) is second_reply_empty
    assert result.model_id == "vendor/second:free"
    # The empty reply was billed too, so the agent's totals must match its ledger rows.
    assert (result.total_tokens_in, result.total_tokens_out) == (220, 4156)
    assert result.total_cost_usd == pytest.approx(0.003)
    assert [r.body["model"] for r in recorded] == [primary, primary]
    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_id)
        assert [(e.model_id, e.status, e.error_code, e.tokens_out) for e in entries] == [
            ("vendor/first:free", "RETRIED", "EMPTY_RESPONSE_CONTENT", 4096),
            (
                "vendor/second:free",
                "FAILED" if second_reply_empty else "SUCCEEDED",
                expected_error,
                60,
            ),
        ]


@pytest.mark.parametrize("limit", ["calls", "budget"])
async def test_empty_reply_retry_still_obeys_the_call_limit_and_budget_caps(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    limit: str,
) -> None:
    run_id = _create_run_in_db(memory_db, assets)
    transport, recorded = _build_mock_transport(
        [_ok_completion("", cost=0.15), _ok_completion(_valid_advocate_payload(), cost=0.0)]
    )
    client = _make_client(memory_db, assets, transport)
    if limit == "calls":
        client.max_http_calls = 1
    with pytest.raises(CallLimitReachedError if limit == "calls" else BudgetExceededError):
        await client.call_advocate(
            assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
        )
    assert len(recorded) == 1
    assert client._reservations == {}
    blocked = [] if limit == "calls" else [("BUDGET_BLOCKED", "BUDGET_EXCEEDED")]
    assert _ledger_rows(memory_db, run_id) == [("RETRIED", "EMPTY_RESPONSE_CONTENT"), *blocked]


@pytest.mark.parametrize("cancel_during", ["http", "validation"])
async def test_cancellation_writes_one_cancelled_row_and_releases_reservation(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    cancel_during: str,
) -> None:
    reached = asyncio.Event()

    async def _hang() -> None:
        reached.set()
        await asyncio.Event().wait()

    async def _handler(_: httpx.Request) -> httpx.Response:
        if cancel_during == "http":
            await _hang()
        return _ok_completion(_valid_advocate_payload(), cost=0.0025)

    async def _on_status(status: str, _: int) -> None:
        if status == "VALIDATING":
            await _hang()

    run_id = _create_run_in_db(memory_db, assets)
    client = _make_client(memory_db, assets, httpx.MockTransport(_handler))
    task = asyncio.create_task(
        client.call_advocate(
            assets.canonical_case.data,
            assets.advocates["jon_snow"].data,
            run_id=run_id,
            on_status=_on_status,
        )
    )
    await asyncio.wait_for(reached.wait(), timeout=5.0)
    assert len(client._reservations) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert client._reservations == {}
    with session_scope(memory_db) as session:
        entries = list_ledger_entries(session, run_id=run_id)
        assert [e.status for e in entries] == ["CANCELLED"]
        # A response that arrived before cancellation is billed at its real cost.
        assert entries[0].cost_usd == (0.0025 if cancel_during == "validation" else 0.0)


async def test_total_deadline_stops_a_slow_drip_body(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    class _DripStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            while True:
                yield b" "
                await asyncio.sleep(0.01)

    client = OpenRouterClient(
        session_factory=memory_db,
        models_config=assets.models_config.data,
        api_key="sk-or-test-key-000111222",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=_DripStream())),
        advocate_timeout_s=0.1,
    )
    run_id = _create_run_in_db(memory_db, assets)
    result = await asyncio.wait_for(
        client.call_advocate(
            assets.canonical_case.data,
            assets.advocates["jon_snow"].data,
            # No timeout_s of its own, so the 0.1s client deadline applies.
            preset_name="frontier_judges",
            run_id=run_id,
        ),
        timeout=5.0,
    )
    assert result.status == "FAILED"
    assert result.error_code == "OPENROUTER_TIMEOUT"
    assert _ledger_rows(memory_db, run_id) == [
        ("RETRIED", "OPENROUTER_TIMEOUT"),
        ("FAILED", "OPENROUTER_TIMEOUT"),
    ]


@pytest.mark.parametrize(
    ("body", "expected_error"),
    [
        ({"error": {"message": "upstream died"}}, "OPENROUTER_API_ERROR"),
        ({"choices": []}, "MISSING_CHOICES"),
    ],
)
@pytest.mark.parametrize("via_fallback", [False, True])
async def test_http_200_errors_record_the_actual_model(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    body: dict[str, Any],
    expected_error: str,
    via_fallback: bool,
) -> None:
    actual_model = "vendor/actual-model"
    payload = {"model": actual_model, "usage": {"cost": 0.001}, **body}
    steps: list[_TransportStep] = [httpx.Response(200, json=payload)]
    if via_fallback:
        steps.insert(0, _error_response(503))
    run_id = _create_run_in_db(memory_db, assets, preset_name="free")
    transport, _ = _build_mock_transport(steps)
    result = await _make_client(memory_db, assets, transport).call_advocate(
        assets.canonical_case.data,
        assets.advocates["jon_snow"].data,
        preset_name="free",
        run_id=run_id,
    )
    assert result.status == "FAILED"
    assert result.model_id == actual_model
    with session_scope(memory_db) as session:
        last = list_ledger_entries(session, run_id=run_id)[-1]
        assert (last.model_id, last.status, last.error_code) == (
            actual_model,
            "FAILED",
            expected_error,
        )


async def test_error_details_are_redacted_before_truncation(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A proxy key matches no sk-or pattern, so only the intact literal can be redacted.
    # It straddles the 300-character cut: truncating first would keep an unmatched prefix.
    monkeypatch.setenv("OPENROUTER_API_KEY", "proxysecret-0123456789")
    run_id = _create_run_in_db(memory_db, assets)
    transport, _ = _build_mock_transport(
        [_error_response(400, "x" * 285 + " proxysecret-0123456789")]
    )
    result = await _make_client(memory_db, assets, transport).call_advocate(
        assets.canonical_case.data, assets.advocates["jon_snow"].data, run_id=run_id
    )
    assert result.error_message is not None
    assert "proxysecret" not in result.error_message


def test_sanitize_text_for_db_handles_nested_structures() -> None:
    dirty = {"k\x00": ["a\ud83d", ("\x00", 1, None)], "emoji": "\U0001f600"}
    assert sanitize_text_for_db(dirty) == {
        "k": ["a\ufffd", ("", 1, None)],
        "emoji": "\U0001f600",
    }
    assert sanitize_text_for_db(None) is None


async def test_free_calls_reserve_nothing_and_paid_calls_reserve_worst_case(
    memory_db: sessionmaker[Session],
    assets: AssetBundle,
) -> None:
    run_id = _create_run_in_db(memory_db, assets)
    with session_scope(memory_db) as session:
        record_ledger_entry(
            session,
            run_id=run_id,
            role_id="tyrion_lannister",
            role_version="v1.0",
            model_id="seed/model",
            tokens_in=1,
            tokens_out=1,
            cost_usd=0.14,
            latency_ms=1,
            status="SUCCEEDED",
        )
    case = assets.canonical_case.data
    jon = assets.advocates["jon_snow"].data
    transport, recorded = _build_mock_transport(
        [_ok_completion(_valid_advocate_payload(), cost=0.0)]
    )
    client = _make_client(memory_db, assets, transport)

    # $0.14 spent of $0.15: a paid call reserving $0.02 is refused before any HTTP...
    with pytest.raises(BudgetExceededError) as exc_info:
        await client.call_advocate(case, jon, preset_name="economy", run_id=run_id)
    assert exc_info.value.exceeded_caps == ("run",)
    assert recorded == []

    # ...while a zero-cost call still fits.
    free_result = await client.call_advocate(case, jon, preset_name="free", run_id=run_id)
    assert free_result.status == "PASSED"
    assert client._reservations == {}
