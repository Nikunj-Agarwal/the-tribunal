"""SQLAlchemy 2.0 ORM models for The Tribunal."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC DateTime column type compatible with SQLite and PostgreSQL."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self,
        value: datetime | None,
        dialect: Dialect,
    ) -> datetime | None:
        _ = dialect
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(
        self,
        value: datetime | None,
        dialect: Dialect,
    ) -> datetime | None:
        _ = dialect
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    """Shared declarative base for all Tribunal ORM tables."""


class CaseRecord(Base):
    """Deduplicated Charge Sheet snapshot identified by canonical SHA-256."""

    __tablename__ = "cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    case_sha256: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow
    )

    runs: Mapped[list[RunRecord]] = relationship(back_populates="case_record")


class RunRecord(Base):
    """Single Tribunal execution run spanning Stage 1 Advocates and Stage 2 Judges."""

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    case_record_id: Mapped[int] = mapped_column(
        ForeignKey("cases.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    preset_name: Mapped[str] = mapped_column(String(64), nullable=False)
    gate_b_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    simulate_failure_role: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True, default="QUEUED"
    )
    total_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    case_record: Mapped[CaseRecord] = relationship(back_populates="runs")
    agent_outputs: Mapped[list[AgentOutputRecord]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    ledger_entries: Mapped[list[LedgerEntryRecord]] = relationship(back_populates="run")
    human_judgment: Mapped[HumanJudgmentRecord | None] = relationship(
        back_populates="run", uselist=False, cascade="all, delete-orphan"
    )


class AgentOutputRecord(Base):
    """Persisted output, Gate A/B validation, and isolation proof per role in a run."""

    __tablename__ = "agent_outputs"
    __table_args__ = (
        UniqueConstraint("run_id", "role_id", name="uq_agent_outputs_run_role"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    role_id: Mapped[str] = mapped_column(String(64), nullable=False)
    role_version: Mapped[str] = mapped_column(String(32), nullable=False)
    role_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_response_text: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    parsed_output_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    gate_a_result_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    gate_b_result_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    isolation_proof_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    error_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    latency_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    run: Mapped[RunRecord] = relationship(back_populates="agent_outputs")


class LedgerEntryRecord(Base):
    """Immutable 1-to-1 financial ledger entry per outbound or budget-blocked LLM attempt."""

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True, nullable=True
    )
    role_id: Mapped[str] = mapped_column(String(64), nullable=False)
    role_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, index=True, default=_utcnow
    )

    run: Mapped[RunRecord | None] = relationship(back_populates="ledger_entries")


class HumanJudgmentRecord(Base):
    """Final non-synthesized judgment recorded by the human user for a run."""

    __tablename__ = "human_judgments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    verdict: Mapped[str] = mapped_column(String(128), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    most_influential_judge: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    run: Mapped[RunRecord] = relationship(back_populates="human_judgment")
