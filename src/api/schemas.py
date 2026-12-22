"""Strict Pydantic v2 request/response contracts for The Tribunal API.

Invariants enforced by schema shape:
- ProtocolArtifact contains zero merged/majority/consensus/recommendation/tally fields.
- BudgetArtifact exposes full latency distributions and never a lone mean_ms field.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from src.core.analytics import AgentBudgetBreakdown, LatencyDistribution, LedgerEntryView
from src.core.orchestrator import ALL_ROLE_IDS
from src.core.schemas import BudgetConfig, ChargeSheet, ModelPreset, StrictBaseModel
from src.db.repository import SpendSummary


class CreateRunRequest(StrictBaseModel):
    """Request payload for creating and launching a Tribunal run."""

    charge_sheet: ChargeSheet
    preset_name: str = "free"
    gate_b_enabled: bool = True
    simulate_failure_role: str | None = None

    @field_validator("simulate_failure_role")
    @classmethod
    def validate_simulate_failure_role(cls, value: str | None) -> str | None:
        if value is not None and value not in ALL_ROLE_IDS:
            raise ValueError(
                f"simulate_failure_role must be None or one of {list(ALL_ROLE_IDS)}; got {value!r}."
            )
        return value


class CreateRunResponse(StrictBaseModel):
    """Accepted response returned immediately by POST /api/runs."""

    run_id: str
    status: str


class RetryResponse(StrictBaseModel):
    """Accepted response returned immediately by POST /api/runs/{run_id}/retry/{role_id}."""

    run_id: str
    role_id: str
    status: str


class RunListItem(StrictBaseModel):
    """Row summary for GET /api/runs (newest first, never merging verdicts)."""

    run_id: str
    case_id: str
    case_title: str
    preset_name: str
    gate_b_enabled: bool
    simulate_failure_role: str | None
    status: str
    total_cost_usd: float
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class SpendSummaryView(StrictBaseModel):
    """JSON mirror of server-side SpendSummary cap tracking."""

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
    alert_caps: list[str]
    exceeded_caps: list[str]

    @classmethod
    def from_summary(cls, summary: SpendSummary) -> SpendSummaryView:
        """Convert a repository SpendSummary dataclass into its API view."""
        return cls(
            run_id=summary.run_id,
            run_spend_usd=summary.run_spend_usd,
            daily_spend_usd=summary.daily_spend_usd,
            lifetime_spend_usd=summary.lifetime_spend_usd,
            max_run_cost_usd=summary.max_run_cost_usd,
            daily_system_cap_usd=summary.daily_system_cap_usd,
            lifetime_system_cap_usd=summary.lifetime_system_cap_usd,
            alert_pct=summary.alert_pct,
            alert_triggered=summary.alert_triggered,
            cap_exceeded=summary.cap_exceeded,
            alert_caps=list(summary.alert_caps),
            exceeded_caps=list(summary.exceeded_caps),
        )


class ModelPresetView(ModelPreset):
    """A configured preset plus whether this deployment can run it."""

    available: bool
    unavailable_reason: str | None


class ModelsResponse(StrictBaseModel):
    """Active model routing presets, budget ceilings, and live spend summary."""

    presets: dict[str, ModelPresetView]
    default_preset: str = "free"
    budget: BudgetConfig
    spend_summary: SpendSummaryView


class AdvocateCardView(StrictBaseModel):
    """Per-advocate card payload within ProtocolArtifact."""

    role_id: str
    display_name: str
    subtitle: str
    side: Literal["defense", "prosecution"]
    stage: Literal["advocate"]
    role_version: str
    role_sha256: str
    model_id: str
    status: str
    attempt_count: int
    brief: dict[str, Any] | None
    gate_a_result: dict[str, Any] | None
    gate_b_result: dict[str, Any] | None
    isolation_proof: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    latency_ms: int | None
    raw_response_text: str | None


class JudgeCardView(StrictBaseModel):
    """Per-judge card payload within ProtocolArtifact."""

    role_id: str
    display_name: str
    framework_thinker: str
    stage: Literal["judge"]
    role_version: str
    role_sha256: str
    model_id: str
    status: str
    attempt_count: int
    ruling: dict[str, Any] | None
    gate_a_result: dict[str, Any] | None
    gate_b_result: dict[str, Any] | None
    isolation_proof: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    latency_ms: int | None
    raw_response_text: str | None


class HumanJudgmentRequest(StrictBaseModel):
    """Request body for recording the human decision-maker's final judgment."""

    verdict: str = Field(min_length=1)
    rationale: str | None = None
    most_influential_judge: str | None = None


class HumanJudgmentView(StrictBaseModel):
    """Persisted human judgment returned alongside a run protocol."""

    verdict: str
    rationale: str | None
    most_influential_judge: str | None
    created_at: datetime
    updated_at: datetime


class ProtocolArtifact(StrictBaseModel):
    """Unmerged deliberative protocol containing 4 advocate briefs and 3 judge rulings."""

    charge_sheet: ChargeSheet
    case_sha256: str
    advocates: list[AdvocateCardView]
    judges: list[JudgeCardView]
    human_judgment: HumanJudgmentView | None


class BudgetArtifact(StrictBaseModel):
    """Financial and latency distribution artifact for a run."""

    per_agent: list[AgentBudgetBreakdown]
    total_tokens_in: int
    total_tokens_out: int
    total_cost_usd: float
    latency_distribution: LatencyDistribution
    ledger_entries: list[LedgerEntryView]
    spend_summary: SpendSummaryView


class RunDetailResponse(StrictBaseModel):
    """Full run representation combining side-by-side Protocol and Budget artifacts."""

    run_id: str
    case_id: str
    preset_name: str
    gate_b_enabled: bool
    simulate_failure_role: str | None
    status: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    protocol: ProtocolArtifact
    budget: BudgetArtifact
