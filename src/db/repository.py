"""Typed repository CRUD operations and Decimal-exact budget spend summaries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from src.core.assets import compute_canonical_sha256
from src.core.schemas import BudgetConfig, ChargeSheet
from src.db.models import (
    AgentOutputRecord,
    CaseRecord,
    HumanJudgmentRecord,
    LedgerEntryRecord,
    RunRecord,
)

# Far below any real price, far above float summing error.
SPEND_DECIMAL_PLACES = 10


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class SpendSummary:
    """Exact server-side spending snapshot against configured USD budget caps."""

    run_id: str | None
    run_spend_usd: float
    daily_spend_usd: float
    lifetime_spend_usd: float
    max_run_cost_usd: float
    daily_system_cap_usd: float
    lifetime_system_cap_usd: float
    alert_pct: int
    alert_triggered: bool
    cap_exceeded: bool
    alert_caps: tuple[str, ...]
    exceeded_caps: tuple[str, ...]


def get_or_create_case(session: Session, charge_sheet: ChargeSheet) -> CaseRecord:
    """Return an existing deduplicated CaseRecord by canonical SHA-256 or insert one."""
    case_sha256 = compute_canonical_sha256(charge_sheet)
    existing = session.scalar(
        select(CaseRecord).where(CaseRecord.case_sha256 == case_sha256)
    )
    if existing is not None:
        return existing

    record = CaseRecord(
        case_id=charge_sheet.case_id,
        case_sha256=case_sha256,
        payload_json=charge_sheet.model_dump(mode="json"),
    )
    session.add(record)
    session.flush()
    return record


def create_run(
    session: Session,
    case_record_id: int,
    preset_name: str = "economy",
    gate_b_enabled: bool = True,
    simulate_failure_role: str | None = None,
    status: str = "QUEUED",
    run_id: str | None = None,
) -> RunRecord:
    """Insert a new RunRecord and return it flushed with its UUID primary key."""
    record = RunRecord(
        id=run_id or str(uuid4()),
        case_record_id=case_record_id,
        preset_name=preset_name,
        gate_b_enabled=gate_b_enabled,
        simulate_failure_role=simulate_failure_role,
        status=status,
        total_cost_usd=0.0,
    )
    session.add(record)
    session.flush()
    return record


def get_run(session: Session, run_id: str) -> RunRecord | None:
    """Fetch a single RunRecord by UUID primary key, or None if missing."""
    return session.get(RunRecord, run_id)


def list_runs(
    session: Session,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[RunRecord]:
    """List RunRecords newest first."""
    stmt = (
        select(RunRecord)
        .order_by(RunRecord.created_at.desc(), RunRecord.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(stmt).all())


def update_run_status(
    session: Session,
    run_id: str,
    status: str,
    error_message: str | None = None,
) -> RunRecord:
    """Update status and optional error_message on an existing RunRecord."""
    run = session.get(RunRecord, run_id)
    if run is None:
        raise ValueError(f"RunRecord not found: {run_id!r}")
    run.status = status
    run.error_message = error_message
    run.updated_at = _utcnow()
    session.flush()
    return run


def upsert_agent_output(
    session: Session,
    *,
    run_id: str,
    stage: str,
    role_id: str,
    role_version: str,
    role_sha256: str,
    model_id: str,
    status: str,
    attempt_count: int = 0,
    raw_response_text: str | None = None,
    parsed_output_json: dict[str, Any] | None = None,
    gate_a_result_json: dict[str, Any] | None = None,
    gate_b_result_json: dict[str, Any] | None = None,
    isolation_proof_json: dict[str, Any] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    latency_ms: int | None = None,
) -> AgentOutputRecord:
    """Create or update the single AgentOutputRecord keyed by ``(run_id, role_id)``."""
    existing = session.scalar(
        select(AgentOutputRecord).where(
            AgentOutputRecord.run_id == run_id,
            AgentOutputRecord.role_id == role_id,
        )
    )
    if existing is None:
        record = AgentOutputRecord(
            run_id=run_id,
            stage=stage,
            role_id=role_id,
            role_version=role_version,
            role_sha256=role_sha256,
            model_id=model_id,
            status=status,
            attempt_count=attempt_count,
            raw_response_text=raw_response_text,
            parsed_output_json=parsed_output_json,
            gate_a_result_json=gate_a_result_json,
            gate_b_result_json=gate_b_result_json,
            isolation_proof_json=isolation_proof_json,
            error_code=error_code,
            error_message=error_message,
            latency_ms=latency_ms,
        )
        session.add(record)
        session.flush()
        return record

    existing.stage = stage
    existing.role_version = role_version
    existing.role_sha256 = role_sha256
    existing.model_id = model_id
    existing.status = status
    existing.attempt_count = attempt_count
    existing.raw_response_text = raw_response_text
    existing.parsed_output_json = parsed_output_json
    existing.gate_a_result_json = gate_a_result_json
    existing.gate_b_result_json = gate_b_result_json
    existing.isolation_proof_json = isolation_proof_json
    existing.error_code = error_code
    existing.error_message = error_message
    existing.latency_ms = latency_ms
    existing.updated_at = _utcnow()
    session.flush()
    return existing


def set_gate_b_result(
    session: Session,
    *,
    run_id: str,
    role_id: str,
    result_json: dict[str, Any],
) -> bool:
    """Attach an audit to a PASSED output, touching nothing else on the row.

    Returns False when the output is missing or no longer PASSED. ``upsert_agent_output``
    overwrites every field, so it must not be used for audits.
    """
    record = session.scalar(
        select(AgentOutputRecord).where(
            AgentOutputRecord.run_id == run_id,
            AgentOutputRecord.role_id == role_id,
            AgentOutputRecord.status == "PASSED",
        )
    )
    if record is None:
        return False
    record.gate_b_result_json = result_json
    record.updated_at = _utcnow()
    session.flush()
    return True


def list_agent_outputs(session: Session, run_id: str) -> list[AgentOutputRecord]:
    """List all AgentOutputRecords for a given run in insertion order."""
    stmt = (
        select(AgentOutputRecord)
        .where(AgentOutputRecord.run_id == run_id)
        .order_by(AgentOutputRecord.id.asc())
    )
    return list(session.scalars(stmt).all())


def record_ledger_entry(
    session: Session,
    *,
    run_id: str | None,
    role_id: str,
    role_version: str,
    model_id: str,
    tokens_in: int,
    tokens_out: int,
    cost_usd: float,
    latency_ms: int,
    status: str,
    error_code: str | None = None,
    created_at: datetime | None = None,
) -> LedgerEntryRecord:
    """Append a ledger row and sync ``RunRecord.total_cost_usd`` in the same transaction."""
    entry = LedgerEntryRecord(
        run_id=run_id,
        role_id=role_id,
        role_version=role_version,
        model_id=model_id,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        status=status,
        error_code=error_code,
        created_at=_ensure_utc(created_at) if created_at is not None else _utcnow(),
    )
    session.add(entry)
    session.flush()

    if run_id is not None:
        run = session.get(RunRecord, run_id)
        if run is not None:
            total_cost = session.scalar(
                select(func.coalesce(func.sum(LedgerEntryRecord.cost_usd), 0.0)).where(
                    LedgerEntryRecord.run_id == run_id
                )
            )
            run.total_cost_usd = float(total_cost or 0.0)
            run.updated_at = _utcnow()
            session.flush()

    return entry


def list_ledger_entries(
    session: Session,
    *,
    run_id: str | None = None,
) -> list[LedgerEntryRecord]:
    """List ledger entries chronologically, optionally filtered by ``run_id``."""
    stmt = select(LedgerEntryRecord)
    if run_id is not None:
        stmt = stmt.where(LedgerEntryRecord.run_id == run_id)
    stmt = stmt.order_by(
        LedgerEntryRecord.created_at.asc(), LedgerEntryRecord.id.asc()
    )
    return list(session.scalars(stmt).all())


def upsert_human_judgment(
    session: Session,
    run_id: str,
    verdict: str,
    rationale: str | None = None,
    most_influential_judge: str | None = None,
) -> HumanJudgmentRecord:
    """Create or update the human user's final judgment for a run."""
    existing = session.scalar(
        select(HumanJudgmentRecord).where(HumanJudgmentRecord.run_id == run_id)
    )
    if existing is None:
        record = HumanJudgmentRecord(
            run_id=run_id,
            verdict=verdict,
            rationale=rationale,
            most_influential_judge=most_influential_judge,
        )
        session.add(record)
        session.flush()
        return record

    existing.verdict = verdict
    existing.rationale = rationale
    existing.most_influential_judge = most_influential_judge
    existing.updated_at = _utcnow()
    session.flush()
    return existing


def get_human_judgment(session: Session, run_id: str) -> HumanJudgmentRecord | None:
    """Fetch the human user's final judgment for a run, or None if not recorded."""
    return session.scalar(
        select(HumanJudgmentRecord).where(HumanJudgmentRecord.run_id == run_id)
    )


def _sum_cost(session: Session, *conditions: ColumnElement[bool]) -> Decimal:
    """Sum ``cost_usd`` in SQL, removing the binary float error that ``SUM`` accumulates.

    Without the rounding, 0.1 + 0.2 would sum to 0.30000000000000004 and could fall on the
    wrong side of a cap.
    """
    total = session.scalar(
        select(func.coalesce(func.sum(LedgerEntryRecord.cost_usd), 0)).where(*conditions)
    )
    return round(Decimal(str(total)), SPEND_DECIMAL_PLACES)


def get_spend_summary(
    session: Session,
    budget: BudgetConfig,
    *,
    run_id: str | None = None,
    now_utc: datetime | None = None,
) -> SpendSummary:
    """Compute exact run, UTC-daily, and lifetime USD spend and alert/cap thresholds."""
    reference_now = _ensure_utc(now_utc) if now_utc is not None else _utcnow()
    day_start = reference_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)

    run_spend_dec = (
        _sum_cost(session, LedgerEntryRecord.run_id == run_id)
        if run_id is not None
        else Decimal(0)
    )
    daily_spend_dec = _sum_cost(
        session,
        LedgerEntryRecord.created_at >= day_start,
        LedgerEntryRecord.created_at < day_end,
    )
    lifetime_spend_dec = _sum_cost(session)

    alert_ratio = Decimal(budget.alert_pct) / Decimal(100)
    checks: list[tuple[str, Decimal, float]] = []
    if run_id is not None:
        checks.append(("run", run_spend_dec, budget.max_run_cost_usd))
    checks.extend(
        [
            ("daily", daily_spend_dec, budget.daily_system_cap_usd),
            ("lifetime", lifetime_spend_dec, budget.lifetime_system_cap_usd),
        ]
    )

    alert_caps: list[str] = []
    exceeded_caps: list[str] = []
    for cap_name, spend_dec, cap_limit in checks:
        cap_dec = Decimal(str(cap_limit))
        alert_threshold = cap_dec * alert_ratio
        if spend_dec >= cap_dec:
            exceeded_caps.append(cap_name)
        if spend_dec >= alert_threshold:
            alert_caps.append(cap_name)

    return SpendSummary(
        run_id=run_id,
        run_spend_usd=float(run_spend_dec),
        daily_spend_usd=float(daily_spend_dec),
        lifetime_spend_usd=float(lifetime_spend_dec),
        max_run_cost_usd=budget.max_run_cost_usd,
        daily_system_cap_usd=budget.daily_system_cap_usd,
        lifetime_system_cap_usd=budget.lifetime_system_cap_usd,
        alert_pct=budget.alert_pct,
        alert_triggered=bool(alert_caps),
        cap_exceeded=bool(exceeded_caps),
        alert_caps=tuple(alert_caps),
        exceeded_caps=tuple(exceeded_caps),
    )
