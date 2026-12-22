"""Benchmark CLI: brief-order stability per judge, and latency/gates/cost per preset.

Dry runs use a mock transport and an in-memory database, and none of their numbers are
measurements. Live runs go through the normal client, database, ledger, and budget caps,
and refuse to start without ``--max-calls``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from pydantic import model_validator
from sqlalchemy.orm import Session, sessionmaker

from src.core.analytics import LatencyDistribution, compute_latency_distribution
from src.core.assets import (
    ADVOCATE_ORDER,
    JUDGE_ORDER,
    AssetBundle,
    compute_canonical_sha256,
    get_default_repo_root,
    load_asset_bundle,
)
from src.core.context_builder import build_judge_isolation_proof
from src.core.gate_a import validate_advocate_brief
from src.core.gate_b import GATE_B_CHECK_IDS, audited_role_id, gate_b_outcome
from src.core.logging import configure_logging, get_logger, redact_secrets
from src.core.openrouter import (
    API_KEY_ENV_VARS,
    AgentCallResult,
    OpenRouterClient,
    OpenRouterError,
    preset_providers,
)
from src.core.orchestrator import TribunalOrchestrator
from src.core.schemas import AdvocateBrief, JudgeRuling, StrictBaseModel
from src.core.text_safety import sanitize_text_for_db
from src.db.models import AgentOutputRecord, LedgerEntryRecord
from src.db.repository import (
    create_run,
    get_or_create_case,
    get_run,
    list_agent_outputs,
    list_ledger_entries,
    update_run_status,
    upsert_agent_output,
)
from src.db.session import create_db_engine, create_session_factory, init_db, session_scope

logger = get_logger(__name__)

OrderName = Literal["canonical", "reversed"]
BRIEF_ORDERS: dict[OrderName, tuple[str, ...]] = {
    "canonical": ADVOCATE_ORDER,
    "reversed": tuple(reversed(ADVOCATE_ORDER)),
}
IST = timezone(timedelta(hours=5, minutes=30))
BRIEFS_PATH = Path("assets") / "benchmarks" / "trb-js-001_briefs.v1.json"
LIVE_RESULTS_DIR = Path("docs") / "benchmarks"
DRY_RUN_MODEL_ID = "dry-run/mock"
DRY_RUN_NOTICE = "DRY RUN: mocked replies. These numbers are not measurements."
_PROMPT_ROLE_RE = re.compile(r"(PROFILE|AUDITED ROLE) \(([a-z_]+) ")


# ---------------------------------------------------------------------------
# Report models
# ---------------------------------------------------------------------------


class BriefsFixture(StrictBaseModel):
    """Four fixed advocate briefs shared by every order-bias trial."""

    fixture_id: str
    version: str
    case_id: str
    provenance: str
    briefs: dict[str, AdvocateBrief]


class CallRow(StrictBaseModel):
    """One ledger row, as evidence for a live result."""

    ledger_id: int
    run_id: str | None
    role_id: str
    model_id: str
    status: str
    error_code: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    created_at: datetime


class ReportHeader(StrictBaseModel):
    """Facts that say what a report is and whether it measured anything."""

    is_measurement: bool
    generated_at_ist: datetime
    max_calls: int | None
    http_calls_dispatched: int
    stopped_early: str | None


class OrderTrial(StrictBaseModel):
    """One judge reading the fixed briefs in one order."""

    judge_id: str
    repeat: int
    order: OrderName
    brief_order: list[str]
    run_id: str
    status: Literal["PASSED", "FAILED", "NOT_RUN"]
    verdict: str | None = None
    model_id: str | None = None
    attempt_count: int = 0
    latency_ms: int | None = None
    error_code: str | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def validate_verdict(self) -> OrderTrial:
        if (self.verdict is not None) != (self.status == "PASSED"):
            raise ValueError("only a PASSED trial has a verdict")
        return self


class OrderPair(StrictBaseModel):
    """One judge's canonical and reversed trials from the same repeat."""

    judge_id: str
    repeat: int
    canonical_verdict: str | None
    reversed_verdict: str | None
    outcome: Literal["SAME", "CHANGED", "NOT_COMPARABLE", "INCOMPLETE"]
    note: str


class OrderBiasReport(StrictBaseModel):
    """Experiment 1. Results are listed per judge and never combined across judges."""

    experiment: Literal["order-bias"] = "order-bias"
    header: ReportHeader
    preset: str
    repeats: int
    fixture_id: str
    fixture_version: str
    fixture_sha256: str
    case_sha256: str
    interpretation: str
    pairs: list[OrderPair]
    trials: list[OrderTrial]
    latency: LatencyDistribution
    calls: list[CallRow]


class PresetMetrics(StrictBaseModel):
    """Experiment 2 results for one preset, with agent and audit calls kept apart."""

    preset: str
    run_ids: list[str]
    run_statuses: list[str]
    agents_called: int
    gate_a_passed_first_attempt: int
    gate_a_passed_after_retry: int
    gate_a_failed: int
    failed_before_gate_a: int
    gate_b_passed: int
    gate_b_flagged: int
    gate_b_failed: int
    gate_b_flags_by_check: dict[str, int]
    agent_latency: LatencyDistribution
    audit_latency: LatencyDistribution
    agent_cost_usd: float
    audit_cost_usd: float
    call_errors: dict[str, int]
    models_served: dict[str, list[str]]
    calls: list[CallRow]


class PresetReport(StrictBaseModel):
    """Experiment 2: full Tribunal runs compared across presets."""

    experiment: Literal["presets"] = "presets"
    header: ReportHeader
    repeats: int
    presets: list[PresetMetrics]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def load_briefs_fixture(bundle: AssetBundle, repo_root: Path | None = None) -> BriefsFixture:
    """Load the fixed briefs, rejecting any set that a real Stage 2 would refuse."""
    root = repo_root if repo_root is not None else get_default_repo_root()
    fixture = BriefsFixture.model_validate_json((root / BRIEFS_PATH).read_text(encoding="utf-8"))
    case = bundle.canonical_case.data
    if fixture.case_id != case.case_id:
        raise ValueError(f"Fixture is for case {fixture.case_id!r}, not {case.case_id!r}.")
    if set(fixture.briefs) != set(ADVOCATE_ORDER):
        raise ValueError(f"Fixture must hold exactly these briefs: {list(ADVOCATE_ORDER)}.")
    for role_id, brief in fixture.briefs.items():
        result = validate_advocate_brief(brief, case, bundle.advocates[role_id].data)
        if not result.passed:
            raise ValueError(f"Fixture brief {role_id} fails Gate A: {result.violations}")
    return fixture


def _call_rows(entries: Sequence[LedgerEntryRecord]) -> list[CallRow]:
    return [
        CallRow(
            ledger_id=entry.id,
            run_id=entry.run_id,
            role_id=entry.role_id,
            model_id=entry.model_id,
            status=entry.status,
            error_code=entry.error_code,
            tokens_in=entry.tokens_in,
            tokens_out=entry.tokens_out,
            cost_usd=entry.cost_usd,
            latency_ms=entry.latency_ms,
            created_at=entry.created_at,
        )
        for entry in entries
    ]


def _entries_for(
    session_factory: sessionmaker[Session], run_ids: Sequence[str]
) -> list[LedgerEntryRecord]:
    with session_scope(session_factory) as session:
        return [
            entry for run_id in run_ids for entry in list_ledger_entries(session, run_id=run_id)
        ]


def _header(
    client: OpenRouterClient, *, is_measurement: bool, stopped_early: str | None
) -> ReportHeader:
    return ReportHeader(
        is_measurement=is_measurement,
        generated_at_ist=datetime.now(IST).replace(microsecond=0),
        max_calls=client.max_http_calls,
        http_calls_dispatched=client.http_calls_dispatched,
        stopped_early=stopped_early,
    )


# ---------------------------------------------------------------------------
# Experiment 1: brief-order stability
# ---------------------------------------------------------------------------


def compare_orders(trials: Sequence[OrderTrial]) -> list[OrderPair]:
    """Pair each judge's two orders within a repeat, without pooling across judges."""
    by_key = {(trial.judge_id, trial.repeat, trial.order): trial for trial in trials}
    pairs: list[OrderPair] = []
    for judge_id in JUDGE_ORDER:
        for repeat in sorted({t.repeat for t in trials if t.judge_id == judge_id}):
            first = by_key[(judge_id, repeat, "canonical")]
            second = by_key[(judge_id, repeat, "reversed")]
            outcome: Literal["SAME", "CHANGED", "NOT_COMPARABLE", "INCOMPLETE"]
            if first.verdict is None or second.verdict is None:
                missing = [t.order for t in (first, second) if t.verdict is None]
                outcome, note = "INCOMPLETE", f"No verdict for: {', '.join(missing)}."
            elif first.model_id != second.model_id:
                outcome = "NOT_COMPARABLE"
                note = f"Different models answered: {first.model_id} and {second.model_id}."
            else:
                outcome = "SAME" if first.verdict == second.verdict else "CHANGED"
                note = f"Both answered by {first.model_id}."
            pairs.append(
                OrderPair(
                    judge_id=judge_id,
                    repeat=repeat,
                    canonical_verdict=first.verdict,
                    reversed_verdict=second.verdict,
                    outcome=outcome,
                    note=note,
                )
            )
    return pairs


def interpretation_note(repeats: int) -> str:
    """State what this sample size can and cannot show."""
    if repeats == 1:
        return (
            "One trial per judge and order. A changed or unchanged verdict cannot be told "
            "apart from ordinary run-to-run variation, so this is not evidence for or against "
            "order bias."
        )
    return (
        f"{repeats} trials per judge and order. Compare any change between orders with how "
        "often the same judge changes its verdict within one order."
    )


async def run_order_bias(
    *,
    client: OpenRouterClient,
    session_factory: sessionmaker[Session],
    bundle: AssetBundle,
    fixture: BriefsFixture,
    preset: str,
    repeats: int,
    is_measurement: bool,
) -> OrderBiasReport:
    """Run each judge on the same briefs in both orders, one call at a time.

    The two orders of a pair run back to back, so an early stop leaves whole pairs behind.
    """
    case = bundle.canonical_case
    trials: list[OrderTrial] = []
    run_ids: dict[tuple[int, OrderName], str] = {}
    with session_scope(session_factory) as session:
        case_record = get_or_create_case(session, case.data)
        for repeat in range(1, repeats + 1):
            for order in BRIEF_ORDERS:
                run_ids[(repeat, order)] = create_run(
                    session,
                    case_record.id,
                    preset_name=preset,
                    gate_b_enabled=False,
                    status="RUNNING_STAGE_2",
                ).id

    stopped_early: str | None = None
    for repeat in range(1, repeats + 1):
        for judge_id in JUDGE_ORDER:
            for order, brief_order in BRIEF_ORDERS.items():
                run_id = run_ids[(repeat, order)]
                trial = OrderTrial(
                    judge_id=judge_id,
                    repeat=repeat,
                    order=order,
                    brief_order=list(brief_order),
                    run_id=run_id,
                    status="NOT_RUN",
                )
                if stopped_early is None:
                    try:
                        result = await client.call_judge(
                            case.data,
                            fixture.briefs,
                            bundle.judges[judge_id].data,
                            preset_name=preset,
                            brief_order=brief_order,
                            run_id=run_id,
                        )
                    except OpenRouterError as exc:
                        # Raised, not returned: a cap, limit, or setup error that would
                        # stop every later call too.
                        stopped_early = f"{exc.error_code}: {redact_secrets(str(exc))}"
                        trial = trial.model_copy(
                            update={
                                "status": "FAILED",
                                "error_code": exc.error_code,
                                "error_message": redact_secrets(str(exc)),
                            }
                        )
                    else:
                        ruling = result.parsed_output
                        trial = OrderTrial(
                            **{
                                **trial.model_dump(),
                                "status": result.status,
                                "verdict": ruling.verdict if ruling is not None else None,
                                "model_id": result.model_id,
                                "attempt_count": result.attempt_count,
                                "latency_ms": result.total_latency_ms,
                                "error_code": result.error_code,
                                "error_message": result.error_message,
                            }
                        )
                        _save_judge_trial(
                            session_factory, bundle, fixture, judge_id, brief_order, run_id, result
                        )
                trials.append(trial)

    with session_scope(session_factory) as session:
        for run_id in run_ids.values():
            passed = [t for t in trials if t.run_id == run_id and t.status == "PASSED"]
            complete = len(passed) == len(JUDGE_ORDER)
            update_run_status(
                session,
                run_id,
                "COMPLETED" if complete else "PARTIAL_FAILURE",
                error_message=None if complete else "Order-bias benchmark run is incomplete.",
            )

    entries = _entries_for(session_factory, list(run_ids.values()))
    return OrderBiasReport(
        header=_header(client, is_measurement=is_measurement, stopped_early=stopped_early),
        preset=preset,
        repeats=repeats,
        fixture_id=fixture.fixture_id,
        fixture_version=fixture.version,
        fixture_sha256=compute_canonical_sha256(fixture),
        case_sha256=case.sha256,
        interpretation=interpretation_note(repeats),
        pairs=compare_orders(trials),
        trials=trials,
        latency=compute_latency_distribution(entries),
        calls=_call_rows(entries),
    )


def _save_judge_trial(
    session_factory: sessionmaker[Session],
    bundle: AssetBundle,
    fixture: BriefsFixture,
    judge_id: str,
    brief_order: Sequence[str],
    run_id: str,
    result: AgentCallResult[JudgeRuling],
) -> None:
    """Persist a trial like a normal judge output, with the brief order in its proof."""
    judge = bundle.judges[judge_id]
    proof = build_judge_isolation_proof(
        bundle.canonical_case.data,
        fixture.briefs,
        judge.data,
        brief_order=brief_order,
        case_sha256=bundle.canonical_case.sha256,
        role_sha256=judge.sha256,
    )
    ruling, gate_a = result.parsed_output, result.gate_a_result
    with session_scope(session_factory) as session:
        upsert_agent_output(
            session,
            run_id=run_id,
            stage="judge",
            role_id=judge_id,
            role_version=result.role_version,
            role_sha256=judge.sha256,
            model_id=result.model_id,
            status=result.status,
            attempt_count=result.attempt_count,
            raw_response_text=sanitize_text_for_db(result.raw_response_text),
            parsed_output_json=(
                sanitize_text_for_db(ruling.model_dump(mode="json")) if ruling else None
            ),
            gate_a_result_json=(
                sanitize_text_for_db(gate_a.model_dump(mode="json")) if gate_a else None
            ),
            isolation_proof_json=dict(proof),
            error_code=result.error_code,
            error_message=sanitize_text_for_db(result.error_message),
            latency_ms=result.total_latency_ms,
        )


# ---------------------------------------------------------------------------
# Experiment 2: preset comparison
# ---------------------------------------------------------------------------


def summarize_preset(
    preset: str,
    run_ids: Sequence[str],
    run_statuses: Sequence[str],
    outputs: Sequence[AgentOutputRecord],
    entries: Sequence[LedgerEntryRecord],
) -> PresetMetrics:
    """Aggregate persisted runs of one preset.

    An agent counts as called only if at least one of its requests was sent. A refusal by a
    budget cap or the call limit is not a call.
    """
    dispatched = {(e.run_id, e.role_id) for e in entries if e.status != "BUDGET_BLOCKED"}
    called = [row for row in outputs if (row.run_id, row.role_id) in dispatched]
    passed = [row for row in called if row.status == "PASSED"]
    failed = [row for row in called if row.status != "PASSED"]
    audits = [row.gate_b_result_json for row in outputs if row.gate_b_result_json is not None]
    outcomes = Counter(gate_b_outcome(audit) for audit in audits)
    flags = Counter(
        str(check["check_id"])
        for audit in audits
        for check in audit["checks"]
        if not check["passed"]
    )
    agent_entries = [e for e in entries if audited_role_id(e.role_id) is None]
    audit_entries = [e for e in entries if audited_role_id(e.role_id) is not None]
    served: dict[str, list[str]] = {}
    for entry in entries:
        if entry.tokens_out > 0 and entry.model_id not in served.setdefault(entry.role_id, []):
            served[entry.role_id].append(entry.model_id)
    return PresetMetrics(
        preset=preset,
        run_ids=list(run_ids),
        run_statuses=list(run_statuses),
        agents_called=len(called),
        gate_a_passed_first_attempt=sum(row.attempt_count == 1 for row in passed),
        gate_a_passed_after_retry=sum(row.attempt_count > 1 for row in passed),
        gate_a_failed=sum(row.gate_a_result_json is not None for row in failed),
        failed_before_gate_a=sum(row.gate_a_result_json is None for row in failed),
        gate_b_passed=outcomes["PASSED"],
        gate_b_flagged=outcomes["FLAGGED"],
        gate_b_failed=outcomes["FAILED"],
        gate_b_flags_by_check={cid: flags[cid] for cid in GATE_B_CHECK_IDS if flags[cid]},
        agent_latency=compute_latency_distribution(agent_entries),
        audit_latency=compute_latency_distribution(audit_entries),
        agent_cost_usd=round(sum(e.cost_usd for e in agent_entries), 6),
        audit_cost_usd=round(sum(e.cost_usd for e in audit_entries), 6),
        call_errors=dict(Counter(e.error_code for e in entries if e.error_code is not None)),
        models_served=served,
        calls=_call_rows(entries),
    )


async def run_preset_comparison(
    *,
    client: OpenRouterClient,
    session_factory: sessionmaker[Session],
    bundle: AssetBundle,
    presets: Sequence[str],
    repeats: int,
    is_measurement: bool,
) -> PresetReport:
    """Run the full Tribunal on the canonical case for each preset, one run at a time."""
    orchestrator = TribunalOrchestrator(session_factory, client, bundle)
    metrics: list[PresetMetrics] = []
    skipped: list[str] = []
    capped: list[str] = []
    for preset in presets:
        run_ids: list[str] = []
        for _ in range(repeats):
            if (
                client.max_http_calls is not None
                and client.http_calls_dispatched >= client.max_http_calls
            ):
                skipped.append(preset)
                continue
            run_id = orchestrator.initialize_run(
                charge_sheet=bundle.canonical_case.data,
                preset_name=preset,
                gate_b_enabled=True,
                simulate_failure_role=None,
            )
            run_ids.append(run_id)
            await orchestrator.start_run(run_id)
        with session_scope(session_factory) as session:
            runs = [get_run(session, run_id) for run_id in run_ids]
            statuses = [run.status for run in runs if run is not None]
            outputs = [row for rid in run_ids for row in list_agent_outputs(session, rid)]
        entries = _entries_for(session_factory, run_ids)
        if any(entry.status == "BUDGET_BLOCKED" for entry in entries):
            capped.append(preset)
        metrics.append(summarize_preset(preset, run_ids, statuses, outputs, entries))
    reasons: list[str] = []
    if skipped or client.http_calls_refused:
        reasons.append(
            f"CALL_LIMIT_REACHED: runs never started: {', '.join(skipped) or 'none'}."
        )
    if capped:
        reasons.append(f"BUDGET_EXCEEDED: a budget cap refused calls for: {', '.join(capped)}.")
    stopped_early = " ".join(reasons) or None
    return PresetReport(
        header=_header(client, is_measurement=is_measurement, stopped_early=stopped_early),
        repeats=repeats,
        presets=metrics,
    )


# ---------------------------------------------------------------------------
# Dry-run transport
# ---------------------------------------------------------------------------


def build_dry_run_transport(bundle: AssetBundle, fixture: BriefsFixture) -> httpx.MockTransport:
    """Answer every prompt with a fixed valid reply, so the harness runs with no network."""

    def _reply(request: httpx.Request) -> httpx.Response:
        prompt = str(json.loads(request.content)["messages"][0]["content"])
        match = _PROMPT_ROLE_RE.search(prompt)
        if match is None:
            raise ValueError("The dry-run transport received a prompt it does not know.")
        kind, role_id = match.groups()
        content: dict[str, Any]
        if kind == "AUDITED ROLE":
            content = {
                "checks": [
                    {"check_id": check_id, "passed": True, "detail": "Mocked check."}
                    for check_id in GATE_B_CHECK_IDS
                ],
                "summary": "Mocked audit.",
            }
        elif role_id in ADVOCATE_ORDER:
            content = fixture.briefs[role_id].model_dump(mode="json")
        else:
            point = {"claim": "Mocked reason.", "fact_ids": ["F6"], "contains_prediction": False}
            content = {
                "question_analysis": [
                    {"question": question, "analysis": "Mocked analysis."}
                    for question in bundle.judges[role_id].data.mandatory_questions
                ],
                "verdict": bundle.canonical_case.data.allowed_verdicts[0],
                "main_principle": "Mocked principle.",
                "reasons": [point, point],
                "strongest_objection": "Mocked objection.",
                "response_to_objection": "Mocked response.",
                "doubt": "Mocked doubt.",
            }
        return httpx.Response(
            200,
            json={
                "model": DRY_RUN_MODEL_ID,
                "choices": [{"message": {"content": json.dumps(content)}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0},
            },
        )

    return httpx.MockTransport(_reply)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _format_latency(label: str, latency: LatencyDistribution) -> str:
    count = len(latency.latencies_ms)
    if count == 0:
        return f"{label}: no calls"
    return (
        f"{label} (n={count}): min={latency.min_ms}ms median={latency.median_ms:.0f}ms "
        f"p95={latency.p95_ms:.0f}ms max={latency.max_ms}ms"
    )


def format_report(report: OrderBiasReport | PresetReport) -> str:
    """Render a plain-text summary. Verdicts stay listed per judge."""
    header = report.header
    lines = ["LIVE MEASUREMENT" if header.is_measurement else DRY_RUN_NOTICE]
    lines.append(
        f"experiment={report.experiment} generated={header.generated_at_ist.isoformat()} "
        f"http_calls={header.http_calls_dispatched} max_calls={header.max_calls}"
    )
    if header.stopped_early is not None:
        lines.append(f"STOPPED EARLY: {header.stopped_early}")
    if isinstance(report, OrderBiasReport):
        lines.append(f"preset={report.preset} repeats={report.repeats}")
        for trial in report.trials:
            lines.append(
                f"  trial {trial.judge_id} #{trial.repeat} {trial.order}: {trial.status} "
                f"verdict={trial.verdict} model={trial.model_id} "
                f"gate_a_attempts={trial.attempt_count} error={trial.error_code}"
            )
        for pair in report.pairs:
            lines.append(
                f"  pair {pair.judge_id} #{pair.repeat}: {pair.outcome} "
                f"(canonical={pair.canonical_verdict}, reversed={pair.reversed_verdict}) "
                f"{pair.note}"
            )
        lines.append(_format_latency("latency per call", report.latency))
        lines.append(report.interpretation)
        return "\n".join(lines)
    for item in report.presets:
        lines += [
            f"preset={item.preset} runs={len(item.run_ids)} statuses={item.run_statuses}",
            f"  Gate A: {item.gate_a_passed_first_attempt} first try, "
            f"{item.gate_a_passed_after_retry} after retry, {item.gate_a_failed} failed, "
            f"{item.failed_before_gate_a} never reached it, of {item.agents_called} agents",
            f"  Gate B: {item.gate_b_passed} passed, {item.gate_b_flagged} flagged, "
            f"{item.gate_b_failed} audits failed; flags={item.gate_b_flags_by_check}",
            "  " + _format_latency("agent calls", item.agent_latency),
            "  " + _format_latency("audit calls", item.audit_latency),
            f"  cost: agents=${item.agent_cost_usd:.6f} audits=${item.audit_cost_usd:.6f}",
            f"  call errors: {item.call_errors}",
        ]
    return "\n".join(lines)


def _default_live_path(experiment: str, presets: Sequence[str]) -> Path:
    stamp = datetime.now(IST).strftime("%Y-%m-%d_%H%M%S")
    name = f"{stamp}_{experiment}_{'-'.join(presets)}.json"
    return get_default_repo_root() / LIVE_RESULTS_DIR / name


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def _build_parser(preset_names: Sequence[str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="experiment", required=True)
    order = commands.add_parser("order-bias", help="judges on fixed briefs in both orders")
    order.add_argument("--preset", choices=preset_names, default="free")
    compare = commands.add_parser("presets", help="full runs compared across presets")
    compare.add_argument(
        "--preset",
        choices=preset_names,
        action="append",
        help="repeat to compare several (dry run default: all)",
    )
    for command in (order, compare):
        command.add_argument("--repeats", type=_positive_int, default=1)
        command.add_argument("--dry-run", action="store_true", help="mock every reply")
        command.add_argument(
            "--max-calls",
            type=_positive_int,
            help="hard limit on HTTP requests, retries included; required for live runs",
        )
        command.add_argument(
            "--json-out",
            type=Path,
            help=f"report path (live default: a new file in {LIVE_RESULTS_DIR.as_posix()}/)",
        )
    return parser


async def _run(args: argparse.Namespace, bundle: AssetBundle) -> int:
    is_live = not args.dry_run
    fixture = load_briefs_fixture(bundle)
    presets: list[str] = (
        [args.preset] if args.experiment == "order-bias" else list(dict.fromkeys(args.preset))
    )
    out_path: Path | None = args.json_out
    if is_live and out_path is None:
        out_path = _default_live_path(args.experiment, presets)
    if out_path is not None and out_path.exists():
        print(f"ERROR: {out_path} already exists; no call was made.", file=sys.stderr)
        return 2

    engine = create_db_engine(None if is_live else "sqlite:///:memory:")
    try:
        init_db(engine)
        session_factory = create_session_factory(engine)
        client = OpenRouterClient(
            session_factory=session_factory,
            models_config=bundle.models_config.data,
            api_key=None if is_live else "dry-run",
            nvidia_api_key=None if is_live else "dry-run",
            transport=None if is_live else build_dry_run_transport(bundle, fixture),
            max_http_calls=args.max_calls,
        )
        report: OrderBiasReport | PresetReport
        if args.experiment == "order-bias":
            report = await run_order_bias(
                client=client,
                session_factory=session_factory,
                bundle=bundle,
                fixture=fixture,
                preset=args.preset,
                repeats=args.repeats,
                is_measurement=is_live,
            )
        else:
            report = await run_preset_comparison(
                client=client,
                session_factory=session_factory,
                bundle=bundle,
                presets=presets,
                repeats=args.repeats,
                is_measurement=is_live,
            )
    finally:
        engine.dispose()

    print(format_report(report))
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(f"report={out_path}")
    return 0 if report.header.stopped_early is None else 1


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint. Returns 1 when a call limit or cap stopped the experiment early."""
    bundle = load_asset_bundle()
    preset_names = list(bundle.models_config.data.presets)
    parser = _build_parser(preset_names)
    args = parser.parse_args(argv)
    if args.dry_run:
        if args.preset is None:
            args.preset = preset_names
    else:
        if args.max_calls is None:
            parser.error("live runs need --max-calls (or use --dry-run)")
        if args.preset is None:
            parser.error("live runs need at least one --preset")
        load_dotenv()
        requested = [args.preset] if isinstance(args.preset, str) else args.preset
        for name in requested:
            for provider in preset_providers(bundle.models_config.data.presets[name]):
                env_name = API_KEY_ENV_VARS[provider]
                if not os.environ.get(env_name, "").strip():
                    parser.error(f"{env_name} is missing; set it in .env")
        configure_logging()
    return asyncio.run(_run(args, bundle))


if __name__ == "__main__":
    raise SystemExit(main())
