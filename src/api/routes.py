"""FastAPI route handlers and SSE streaming for The Tribunal."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.api.rate_limit import SlidingWindowRateLimiter, extract_client_ip
from src.api.schemas import (
    AdvocateCardView,
    BudgetArtifact,
    CreateRunRequest,
    CreateRunResponse,
    HumanJudgmentRequest,
    HumanJudgmentView,
    JudgeCardView,
    ModelPresetView,
    ModelsResponse,
    ProtocolArtifact,
    RetryResponse,
    RunDetailResponse,
    RunListItem,
    SpendSummaryView,
)
from src.core.analytics import compute_budget_metrics
from src.core.assets import ADVOCATE_ORDER, JUDGE_ORDER, AssetBundle
from src.core.openrouter import (
    API_KEY_ENV_VARS,
    OpenRouterClient,
    is_paid_preset,
    preset_providers,
)
from src.core.orchestrator import (
    RoleNotFoundError,
    RunConflictError,
    RunEventBus,
    RunNotFoundError,
    TribunalOrchestrator,
)
from src.core.schemas import ChargeSheet, ModelPreset
from src.core.text_safety import sanitize_text_for_db
from src.db.models import CaseRecord
from src.db.repository import (
    get_human_judgment,
    get_run,
    get_spend_summary,
    list_agent_outputs,
    list_ledger_entries,
    list_runs,
    upsert_human_judgment,
)
from src.db.session import session_scope

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
JUDGEABLE_RUN_STATUSES: frozenset[str] = frozenset(
    {"COMPLETED", "PARTIAL_FAILURE", "BUDGET_EXCEEDED"}
)

PAID_PRESETS_DISABLED_REASON = "Disabled in free-only deployment"

router = APIRouter()


def _get_session_factory(request: Request) -> sessionmaker[Session]:
    return cast(sessionmaker[Session], request.app.state.session_factory)


def _get_asset_bundle(request: Request) -> AssetBundle:
    return cast(AssetBundle, request.app.state.asset_bundle)


def _get_orchestrator(request: Request) -> TribunalOrchestrator:
    return cast(TribunalOrchestrator, request.app.state.orchestrator)


def _get_event_bus(request: Request) -> RunEventBus:
    return cast(RunEventBus, request.app.state.event_bus)


def _get_heartbeat_seconds(request: Request) -> float:
    return cast(float, request.app.state.heartbeat_seconds)


def _enforce_rate_limit(request: Request, limiter: SlidingWindowRateLimiter) -> None:
    """Raise HTTP 429 with ``Retry-After`` once the client exhausts ``limiter``."""
    client_ip = extract_client_ip(
        request,
        trusted_proxy_hops=cast(int, request.app.state.trusted_proxy_hops),
    )
    allowed, retry_after = limiter.check_and_record(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Retry after {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


def _enforce_system_budget(request: Request) -> None:
    """Raise HTTP 402 when a daily or lifetime cap is spent, before writing any row."""
    budget = _get_asset_bundle(request).models_config.data.budget
    with session_scope(_get_session_factory(request)) as session:
        summary = get_spend_summary(session, budget, run_id=None)
    if summary.cap_exceeded:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "error_code": "BUDGET_EXCEEDED",
                "message": (
                    f"System budget cap exceeded for {list(summary.exceeded_caps)} "
                    f"(daily=${summary.daily_spend_usd:.4f}/${summary.daily_system_cap_usd:.4f}, "
                    f"lifetime=${summary.lifetime_spend_usd:.4f}/"
                    f"${summary.lifetime_system_cap_usd:.4f})."
                ),
                "exceeded_caps": list(summary.exceeded_caps),
                "spend_summary": SpendSummaryView.from_summary(summary).model_dump(mode="json"),
            },
        )


def _preset_unavailable_reason(request: Request, preset: ModelPreset) -> str | None:
    """Return why this deployment cannot run ``preset``, or None when it can."""
    if is_paid_preset(preset) and not cast(bool, request.app.state.allow_paid_presets):
        return PAID_PRESETS_DISABLED_REASON
    client = cast(OpenRouterClient, request.app.state.openrouter_client)
    for provider in preset_providers(preset):
        if not client.is_provider_configured(provider):
            return f"{API_KEY_ENV_VARS[provider]} not configured"
    return None


def _enforce_preset_available(request: Request, preset_name: str) -> None:
    """Raise HTTP 400 when a configured preset is unavailable, before writing any row."""
    preset = _get_asset_bundle(request).models_config.data.presets.get(preset_name)
    reason = None if preset is None else _preset_unavailable_reason(request, preset)
    if reason is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Model preset {preset_name!r} is unavailable: {reason}.",
        )


def _format_sse(event_type: str, data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event_type}\ndata: {payload}\n\n"


def build_run_detail(
    session: Session,
    run_id: str,
    asset_bundle: AssetBundle,
) -> RunDetailResponse:
    """Assemble the complete RunDetailResponse for GET /api/runs/{run_id} and SSE snapshots."""
    run = get_run(session, run_id)
    if run is None:
        raise RunNotFoundError(f"Run not found: {run_id!r}")

    case_record = session.get(CaseRecord, run.case_record_id)
    if case_record is None:
        raise RunNotFoundError(f"Case record missing for run {run_id!r}.")
    charge_sheet = ChargeSheet.model_validate(case_record.payload_json)

    agent_outputs = list_agent_outputs(session, run_id)
    outputs_by_role = {row.role_id: row for row in agent_outputs}

    advocates: list[AdvocateCardView] = []
    for role_id in ADVOCATE_ORDER:
        adv_asset = asset_bundle.advocates[role_id]
        row = outputs_by_role.get(role_id)
        advocates.append(
            AdvocateCardView(
                role_id=role_id,
                display_name=adv_asset.data.display_name,
                subtitle=adv_asset.data.subtitle,
                side=adv_asset.data.side,
                stage="advocate",
                role_version=row.role_version if row is not None else adv_asset.data.version,
                role_sha256=row.role_sha256 if row is not None else adv_asset.sha256,
                model_id=row.model_id if row is not None else "",
                status=row.status if row is not None else "QUEUED",
                attempt_count=row.attempt_count if row is not None else 0,
                brief=row.parsed_output_json if row is not None else None,
                gate_a_result=row.gate_a_result_json if row is not None else None,
                gate_b_result=row.gate_b_result_json if row is not None else None,
                isolation_proof=row.isolation_proof_json if row is not None else None,
                error_code=row.error_code if row is not None else None,
                error_message=row.error_message if row is not None else None,
                latency_ms=row.latency_ms if row is not None else None,
                raw_response_text=row.raw_response_text if row is not None else None,
            )
        )

    judges: list[JudgeCardView] = []
    for role_id in JUDGE_ORDER:
        judge_asset = asset_bundle.judges[role_id]
        row = outputs_by_role.get(role_id)
        judges.append(
            JudgeCardView(
                role_id=role_id,
                display_name=judge_asset.data.display_name,
                framework_thinker=judge_asset.data.framework_thinker,
                stage="judge",
                role_version=row.role_version if row is not None else judge_asset.data.version,
                role_sha256=row.role_sha256 if row is not None else judge_asset.sha256,
                model_id=row.model_id if row is not None else "",
                status=row.status if row is not None else "QUEUED",
                attempt_count=row.attempt_count if row is not None else 0,
                ruling=row.parsed_output_json if row is not None else None,
                gate_a_result=row.gate_a_result_json if row is not None else None,
                gate_b_result=row.gate_b_result_json if row is not None else None,
                isolation_proof=row.isolation_proof_json if row is not None else None,
                error_code=row.error_code if row is not None else None,
                error_message=row.error_message if row is not None else None,
                latency_ms=row.latency_ms if row is not None else None,
                raw_response_text=row.raw_response_text if row is not None else None,
            )
        )

    human_record = get_human_judgment(session, run_id)
    human_judgment = (
        HumanJudgmentView(
            verdict=human_record.verdict,
            rationale=human_record.rationale,
            most_influential_judge=human_record.most_influential_judge,
            created_at=human_record.created_at,
            updated_at=human_record.updated_at,
        )
        if human_record is not None
        else None
    )

    ledger_entries = list_ledger_entries(session, run_id=run_id)
    budget_metrics = compute_budget_metrics(agent_outputs, ledger_entries)
    spend_summary = get_spend_summary(
        session,
        asset_bundle.models_config.data.budget,
        run_id=run_id,
    )

    return RunDetailResponse(
        run_id=run.id,
        case_id=charge_sheet.case_id,
        preset_name=run.preset_name,
        gate_b_enabled=run.gate_b_enabled,
        simulate_failure_role=run.simulate_failure_role,
        status=run.status,
        error_message=run.error_message,
        created_at=run.created_at,
        updated_at=run.updated_at,
        protocol=ProtocolArtifact(
            charge_sheet=charge_sheet,
            case_sha256=case_record.case_sha256,
            advocates=advocates,
            judges=judges,
            human_judgment=human_judgment,
        ),
        budget=BudgetArtifact(
            per_agent=budget_metrics.per_agent,
            total_tokens_in=budget_metrics.total_tokens_in,
            total_tokens_out=budget_metrics.total_tokens_out,
            total_cost_usd=budget_metrics.total_cost_usd,
            latency_distribution=budget_metrics.latency_distribution,
            ledger_entries=budget_metrics.ledger_entries,
            spend_summary=SpendSummaryView.from_summary(spend_summary),
        ),
    )


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok"}


@router.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    """Serve the Tribunal static UI entry page."""
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/api/cases/canonical", response_model=ChargeSheet)
async def get_canonical_case(request: Request) -> ChargeSheet:
    """Return the canonical TRB-JS-001 Charge Sheet."""
    return _get_asset_bundle(request).canonical_case.data


@router.get("/api/models", response_model=ModelsResponse)
async def get_models(request: Request) -> ModelsResponse:
    """Return model routing presets, budget ceilings, and live spend totals."""
    asset_bundle = _get_asset_bundle(request)
    models_config = asset_bundle.models_config.data
    with session_scope(_get_session_factory(request)) as session:
        summary = get_spend_summary(session, models_config.budget, run_id=None)
    presets: dict[str, ModelPresetView] = {}
    for name, preset in models_config.presets.items():
        reason = _preset_unavailable_reason(request, preset)
        presets[name] = ModelPresetView(
            **dict(preset), available=reason is None, unavailable_reason=reason
        )
    return ModelsResponse(
        presets=presets,
        default_preset="free",
        budget=models_config.budget,
        spend_summary=SpendSummaryView.from_summary(summary),
    )


@router.get("/api/runs", response_model=list[RunListItem])
async def get_runs(request: Request) -> list[RunListItem]:
    """List past Tribunal runs newest first without merging judge verdicts."""
    with session_scope(_get_session_factory(request)) as session:
        runs = list_runs(session)
        case_ids = {run.case_record_id for run in runs}
        cases_by_id: dict[int, CaseRecord] = {}
        if case_ids:
            records = session.scalars(
                select(CaseRecord).where(CaseRecord.id.in_(case_ids))
            ).all()
            cases_by_id = {record.id: record for record in records}

        items: list[RunListItem] = []
        for run in runs:
            case_record = cases_by_id.get(run.case_record_id)
            if case_record is None:
                continue
            payload = case_record.payload_json
            case_title = str(payload.get("title", case_record.case_id))
            items.append(
                RunListItem(
                    run_id=run.id,
                    case_id=case_record.case_id,
                    case_title=case_title,
                    preset_name=run.preset_name,
                    gate_b_enabled=run.gate_b_enabled,
                    simulate_failure_role=run.simulate_failure_role,
                    status=run.status,
                    total_cost_usd=run.total_cost_usd,
                    error_message=run.error_message,
                    created_at=run.created_at,
                    updated_at=run.updated_at,
                )
            )
        return items


@router.post(
    "/api/runs",
    response_model=CreateRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_run_endpoint(
    payload: CreateRunRequest,
    request: Request,
) -> CreateRunResponse:
    """Validate rate limit, preset, and system caps, then queue and start a Tribunal run."""
    _enforce_rate_limit(request, request.app.state.rate_limiter)

    asset_bundle = _get_asset_bundle(request)
    models_config = asset_bundle.models_config.data
    if payload.preset_name not in models_config.presets:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unknown model preset {payload.preset_name!r}; "
                f"available presets: {sorted(models_config.presets)}."
            ),
        )
    _enforce_preset_available(request, payload.preset_name)

    _enforce_system_budget(request)

    orchestrator = _get_orchestrator(request)
    run_id = orchestrator.initialize_run(
        charge_sheet=payload.charge_sheet,
        preset_name=payload.preset_name,
        gate_b_enabled=payload.gate_b_enabled,
        simulate_failure_role=payload.simulate_failure_role,
    )
    orchestrator.start_run(run_id)
    return CreateRunResponse(run_id=run_id, status="QUEUED")


@router.get("/api/runs/{run_id}", response_model=RunDetailResponse)
async def get_run_detail(run_id: str, request: Request) -> RunDetailResponse:
    """Return full run state including unmerged Protocol and Budget artifacts."""
    asset_bundle = _get_asset_bundle(request)
    try:
        with session_scope(_get_session_factory(request)) as session:
            return build_run_detail(session, run_id, asset_bundle)
    except RunNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/api/runs/{run_id}/stream")
async def stream_run(run_id: str, request: Request) -> StreamingResponse:
    """Stream initial DB snapshot followed by live SSE state transitions for a run."""
    event_bus = _get_event_bus(request)
    session_factory = _get_session_factory(request)
    asset_bundle = _get_asset_bundle(request)
    heartbeat_seconds = _get_heartbeat_seconds(request)
    orchestrator = _get_orchestrator(request)

    with session_scope(session_factory) as session:
        if get_run(session, run_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Run not found: {run_id!r}",
            )

    async def _event_generator() -> AsyncIterator[str]:
        # Subscribing here, not in the endpoint, means a client that drops before the
        # first chunk never registers a queue that nothing would clean up.
        queue = event_bus.subscribe(run_id)
        try:
            # No await between subscribe, snapshot, and the liveness check: together they
            # are atomic on the event loop, so no transition can slip between them.
            with session_scope(session_factory) as session:
                snapshot = build_run_detail(session, run_id, asset_bundle)
            is_live = orchestrator.is_run_active(run_id)

            yield _format_sse("snapshot", snapshot.model_dump(mode="json"))
            if not is_live:
                return  # Terminal, or orphaned: no further event can ever arrive.
            while True:
                if await request.is_disconnected():
                    return
                try:
                    envelope = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except TimeoutError:
                    if queue.empty() and not orchestrator.is_run_active(run_id):
                        return
                    yield ": keepalive\n\n"
                    continue
                event_type = str(envelope["event"])
                yield _format_sse(event_type, envelope["data"])
                if event_type == "run_terminal":
                    return
        finally:
            event_bus.unsubscribe(run_id, queue)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/api/runs/{run_id}/retry/{role_id}",
    response_model=RetryResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_agent_endpoint(
    run_id: str,
    role_id: str,
    request: Request,
) -> RetryResponse:
    """Retry a single failed advocate or judge without mutating run failure provenance."""
    _enforce_rate_limit(request, request.app.state.retry_rate_limiter)
    with session_scope(_get_session_factory(request)) as session:
        run = get_run(session, run_id)
        preset_name = None if run is None else run.preset_name
    if preset_name is not None:
        # Otherwise an older paid run could still spend money after paid presets are disabled.
        _enforce_preset_available(request, preset_name)
    _enforce_system_budget(request)
    orchestrator = _get_orchestrator(request)
    try:
        orchestrator.retry_agent(run_id, role_id)
    except (RunNotFoundError, RoleNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except RunConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return RetryResponse(run_id=run_id, role_id=role_id, status="QUEUED")


@router.post("/api/runs/{run_id}/human-judgment", response_model=HumanJudgmentView)
async def save_human_judgment(
    run_id: str,
    payload: HumanJudgmentRequest,
    request: Request,
) -> HumanJudgmentView:
    """Persist the human decision-maker's final verdict and rationale for a run."""
    with session_scope(_get_session_factory(request)) as session:
        run = get_run(session, run_id)
        if run is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Run not found: {run_id!r}",
            )
        if run.status not in JUDGEABLE_RUN_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Run {run_id!r} has status {run.status!r}; a final judgment requires "
                    f"one of {sorted(JUDGEABLE_RUN_STATUSES)}."
                ),
            )
        case_record = session.get(CaseRecord, run.case_record_id)
        if case_record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Case record missing for run {run_id!r}.",
            )
        charge_sheet = ChargeSheet.model_validate(case_record.payload_json)
        if payload.verdict not in charge_sheet.allowed_verdicts:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"verdict {payload.verdict!r} is not in allowed_verdicts "
                    f"{charge_sheet.allowed_verdicts}."
                ),
            )
        if (
            payload.most_influential_judge is not None
            and payload.most_influential_judge not in JUDGE_ORDER
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"most_influential_judge {payload.most_influential_judge!r} "
                    f"must be None or one of {list(JUDGE_ORDER)}."
                ),
            )
        record = upsert_human_judgment(
            session,
            run_id=run_id,
            verdict=payload.verdict,
            rationale=sanitize_text_for_db(payload.rationale),
            most_influential_judge=payload.most_influential_judge,
        )
        return HumanJudgmentView(
            verdict=record.verdict,
            rationale=record.rationale,
            most_influential_judge=record.most_influential_judge,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
