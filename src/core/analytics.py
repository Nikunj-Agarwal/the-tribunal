"""Pure budget, cost, and latency analytics over persisted Tribunal records."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from src.core.assets import ADVOCATE_ORDER, JUDGE_ORDER
from src.core.gate_b import audited_role_id, gate_b_ledger_role_id, gate_b_outcome
from src.core.schemas import StrictBaseModel

if TYPE_CHECKING:
    from src.db.models import AgentOutputRecord, LedgerEntryRecord

_JUDGE_SET: frozenset[str] = frozenset(JUDGE_ORDER)
_GATE_B_ORDER: tuple[str, ...] = tuple(
    gate_b_ledger_role_id(role_id) for role_id in (*ADVOCATE_ORDER, *JUDGE_ORDER)
)
_DISPLAY_ORDER: tuple[str, ...] = (*ADVOCATE_ORDER, *JUDGE_ORDER, *_GATE_B_ORDER)

BudgetStage = Literal["advocate", "judge", "gate_b"]


class AgentBudgetBreakdown(StrictBaseModel):
    """Aggregated token, cost, latency, and outcome metrics for one role in a run.

    Gate B audits are billed under ``<role_id>:gate_b``, so they get their own entries and
    never inflate the audited agent's figures.
    """

    role_id: str
    stage: BudgetStage
    model_id: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    outcome: str
    attempt_count: int


class LatencyDistribution(StrictBaseModel):
    """Order-statistic latency summary excluding BUDGET_BLOCKED rows (no mean_ms)."""

    latencies_ms: list[int]
    min_ms: int | None
    median_ms: float | None
    p95_ms: float | None
    max_ms: int | None


class LedgerEntryView(StrictBaseModel):
    """Read-only API projection of a single append-only ledger row."""

    id: int
    run_id: str | None
    role_id: str
    role_version: str
    model_id: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    status: str
    error_code: str | None
    created_at: datetime


class BudgetMetrics(StrictBaseModel):
    """Complete run-level budget breakdown, latency quantiles, and ledger entries."""

    per_agent: list[AgentBudgetBreakdown]
    total_tokens_in: int
    total_tokens_out: int
    total_cost_usd: float
    latency_distribution: LatencyDistribution
    ledger_entries: list[LedgerEntryView]


@dataclass
class _RoleLedgerAccumulator:
    tokens_in: int = 0
    tokens_out: int = 0
    cost_dec: Decimal = Decimal("0")
    latency_ms: int = 0
    dispatched_count: int = 0
    latest_key: tuple[datetime, int] | None = None
    latest_model_id: str = ""
    latest_status: str = ""


def compute_percentile(sorted_values: Sequence[int], percentile: float) -> float | None:
    """Compute a linear-interpolated percentile over pre-sorted integer values."""
    count = len(sorted_values)
    if count == 0:
        return None
    if count == 1:
        return float(sorted_values[0])

    rank = (count - 1) * (percentile / 100.0)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return float(sorted_values[lower])

    weight = rank - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * weight


def compute_latency_distribution(
    ledger_entries: Sequence[LedgerEntryRecord],
) -> LatencyDistribution:
    """Compute min, median, p95, and max latency excluding BUDGET_BLOCKED rows."""
    sorted_latencies = sorted(
        entry.latency_ms for entry in ledger_entries if entry.status != "BUDGET_BLOCKED"
    )
    if not sorted_latencies:
        return LatencyDistribution(
            latencies_ms=[],
            min_ms=None,
            median_ms=None,
            p95_ms=None,
            max_ms=None,
        )

    return LatencyDistribution(
        latencies_ms=sorted_latencies,
        min_ms=sorted_latencies[0],
        median_ms=compute_percentile(sorted_latencies, 50.0),
        p95_ms=compute_percentile(sorted_latencies, 95.0),
        max_ms=sorted_latencies[-1],
    )


def _resolve_stage(
    role_id: str,
    output: AgentOutputRecord | None,
) -> BudgetStage:
    if audited_role_id(role_id) is not None:
        return "gate_b"
    if output is not None:
        if output.stage == "judge":
            return "judge"
        if output.stage == "advocate":
            return "advocate"
    if role_id in _JUDGE_SET:
        return "judge"
    return "advocate"


def compute_budget_metrics(
    agent_outputs: Sequence[AgentOutputRecord],
    ledger_entries: Sequence[LedgerEntryRecord],
) -> BudgetMetrics:
    """Aggregate per-agent and run-level budget, latency, and ledger views."""
    outputs_by_role: dict[str, AgentOutputRecord] = {
        output.role_id: output for output in agent_outputs
    }
    accumulators: dict[str, _RoleLedgerAccumulator] = {}

    total_tokens_in = 0
    total_tokens_out = 0
    total_cost_dec = Decimal("0")
    ledger_views: list[LedgerEntryView] = []

    for entry in ledger_entries:
        cost_dec = Decimal(str(entry.cost_usd))
        total_tokens_in += entry.tokens_in
        total_tokens_out += entry.tokens_out
        total_cost_dec += cost_dec

        acc = accumulators.get(entry.role_id)
        if acc is None:
            acc = _RoleLedgerAccumulator()
            accumulators[entry.role_id] = acc

        acc.tokens_in += entry.tokens_in
        acc.tokens_out += entry.tokens_out
        acc.cost_dec += cost_dec
        acc.latency_ms += entry.latency_ms
        if entry.status != "BUDGET_BLOCKED":
            acc.dispatched_count += 1

        entry_key = (entry.created_at, entry.id)
        if acc.latest_key is None or entry_key >= acc.latest_key:
            acc.latest_key = entry_key
            acc.latest_model_id = entry.model_id
            acc.latest_status = entry.status

        ledger_views.append(
            LedgerEntryView(
                id=entry.id,
                run_id=entry.run_id,
                role_id=entry.role_id,
                role_version=entry.role_version,
                model_id=entry.model_id,
                tokens_in=entry.tokens_in,
                tokens_out=entry.tokens_out,
                cost_usd=entry.cost_usd,
                latency_ms=entry.latency_ms,
                status=entry.status,
                error_code=entry.error_code,
                created_at=entry.created_at,
            )
        )

    all_role_ids = set(outputs_by_role) | set(accumulators)
    ordered_role_ids = [
        role_id for role_id in _DISPLAY_ORDER if role_id in all_role_ids
    ] + sorted(all_role_ids.difference(_DISPLAY_ORDER))

    per_agent: list[AgentBudgetBreakdown] = []
    for role_id in ordered_role_ids:
        output = outputs_by_role.get(role_id)
        acc = accumulators.get(role_id)
        model_id = (
            output.model_id
            if output is not None
            else (acc.latest_model_id if acc is not None else "")
        )
        outcome = (
            output.status
            if output is not None
            else (acc.latest_status if acc is not None else "")
        )
        audited_id = audited_role_id(role_id)
        audited = outputs_by_role.get(audited_id) if audited_id is not None else None
        if audited is not None and audited.gate_b_result_json is not None:
            outcome = gate_b_outcome(audited.gate_b_result_json)
        attempt_count = (
            output.attempt_count
            if output is not None
            else (acc.dispatched_count if acc is not None else 0)
        )
        per_agent.append(
            AgentBudgetBreakdown(
                role_id=role_id,
                stage=_resolve_stage(role_id, output),
                model_id=model_id,
                tokens_in=acc.tokens_in if acc is not None else 0,
                tokens_out=acc.tokens_out if acc is not None else 0,
                cost_usd=float(acc.cost_dec) if acc is not None else 0.0,
                latency_ms=acc.latency_ms if acc is not None else 0,
                outcome=outcome,
                attempt_count=attempt_count,
            )
        )

    return BudgetMetrics(
        per_agent=per_agent,
        total_tokens_in=total_tokens_in,
        total_tokens_out=total_tokens_out,
        total_cost_usd=float(total_cost_dec),
        latency_distribution=compute_latency_distribution(ledger_entries),
        ledger_entries=ledger_views,
    )
