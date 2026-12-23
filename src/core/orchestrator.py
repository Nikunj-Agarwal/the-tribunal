"""Async Tribunal orchestrator and bounded in-memory SSE event bus."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from src.core.assets import ADVOCATE_ORDER, JUDGE_ORDER, AssetBundle, compute_canonical_sha256
from src.core.context_builder import build_advocate_isolation_proof, build_judge_isolation_proof
from src.core.gate_b import (
    GateBResult,
    gate_b_failure,
    gate_b_ledger_role_id,
    gate_b_outcome,
)
from src.core.logging import get_logger, redact_secrets
from src.core.openrouter import (
    AgentCallResult,
    BudgetExceededError,
    OpenRouterClient,
    OpenRouterConfigError,
    OpenRouterError,
    resolve_model_selection,
)
from src.core.schemas import AdvocateBrief, ChargeSheet, JudgeRuling
from src.core.text_safety import sanitize_text_for_db
from src.db.models import AgentOutputRecord, CaseRecord, RunRecord
from src.db.repository import (
    create_run,
    get_or_create_case,
    get_run,
    list_agent_outputs,
    set_gate_b_result,
    update_run_status,
    upsert_agent_output,
)
from src.db.session import session_scope

logger = get_logger(__name__)

TERMINAL_RUN_STATUSES: frozenset[str] = frozenset(
    {"COMPLETED", "FAILED_STAGE_1", "PARTIAL_FAILURE", "BUDGET_EXCEEDED"}
)
ACTIVE_AGENT_STATUSES: frozenset[str] = frozenset({"RUNNING", "VALIDATING", "RETRYING"})
UNFINISHED_AGENT_STATUSES: frozenset[str] = ACTIVE_AGENT_STATUSES | {"QUEUED"}
ALL_ROLE_IDS: tuple[str, ...] = (*ADVOCATE_ORDER, *JUDGE_ORDER)
INTERRUPTED_MESSAGE = "Run interrupted by server shutdown."
DB_ERROR_MESSAGE = "Database error while persisting agent result."


class RunNotFoundError(LookupError):
    """Raised when a requested run ID does not exist."""


class RoleNotFoundError(LookupError):
    """Raised when a requested role ID is unknown or missing from a run."""


class RunConflictError(RuntimeError):
    """Raised when an operation conflicts with the current run or agent state."""


class AuditAlreadyCompletedError(RuntimeError):
    """Raised on an attempt to repeat a Gate B audit that already gave a result."""


@dataclass(frozen=True)
class _RunContext:
    """Detached immutable snapshot of run metadata safe to carry across awaits."""

    run_id: str
    preset_name: str
    gate_b_enabled: bool
    simulate_failure_role: str | None
    charge_sheet: ChargeSheet
    case_sha256: str


@dataclass(frozen=True)
class _AgentRowSnapshot:
    """Detached snapshot of an AgentOutputRecord used after closing a DB session."""

    role_id: str
    status: str
    error_code: str | None
    parsed_output_json: dict[str, Any] | None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _redact_optional(message: str | None) -> str | None:
    if message is None:
        return None
    return sanitize_text_for_db(redact_secrets(message))


def _public_error(exc: Exception) -> tuple[str, str]:
    """Map an unexpected exception to an ``(error_code, message)`` safe for the public API.

    SQLAlchemy messages embed SQL text and connection details, so they stay in the logs.
    """
    if isinstance(exc, SQLAlchemyError):
        return "PERSISTENCE_ERROR", DB_ERROR_MESSAGE
    if isinstance(exc, OpenRouterError):
        return exc.error_code, redact_secrets(str(exc))
    return "UNEXPECTED_ERROR", redact_secrets(f"{type(exc).__name__}: {exc}")


def _stage_2_outcome(judges: Mapping[str, tuple[str, str | None]]) -> tuple[str, str | None]:
    """Return the terminal run status and message earned by ``role -> (status, error_code)``."""
    failed = [
        judge_id for judge_id in JUDGE_ORDER if judges.get(judge_id, ("", None))[0] != "PASSED"
    ]
    if not failed:
        return "COMPLETED", None
    if any(judges.get(judge_id, ("", None))[1] == "BUDGET_EXCEEDED" for judge_id in failed):
        return (
            "BUDGET_EXCEEDED",
            f"Stage 2 halted due to budget cap exceeded (judges: {', '.join(failed)}).",
        )
    return (
        "PARTIAL_FAILURE",
        f"Stage 2 partial failure (judges without a passed ruling: {', '.join(failed)}).",
    )


class RunEventBus:
    """Lightweight bounded async pub/sub bus keyed by ``run_id`` for SSE updates."""

    def __init__(self, max_queue_size: int = 256) -> None:
        if max_queue_size < 1:
            raise ValueError("max_queue_size must be >= 1.")
        self._max_queue_size = max_queue_size
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def subscribe(self, run_id: str) -> asyncio.Queue[dict[str, Any]]:
        """Register and return a bounded queue receiving events for ``run_id``."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.setdefault(run_id, set()).add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a subscriber queue and prune empty run buckets."""
        subscribers = self._subscribers.get(run_id)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(run_id, None)

    def publish(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        """Non-blocking publish dropping the oldest queued event when a subscriber is full."""
        subscribers = self._subscribers.get(run_id)
        if not subscribers:
            return
        envelope: dict[str, Any] = {"event": event_type, "data": payload}
        for queue in tuple(subscribers):
            try:
                queue.put_nowait(envelope)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    queue.put_nowait(envelope)
                except asyncio.QueueFull:
                    pass


class TribunalOrchestrator:
    """Coordinates isolated Stage 1 Advocates and Stage 2 Judges with barrier gating."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        openrouter_client: OpenRouterClient,
        asset_bundle: AssetBundle,
        event_bus: RunEventBus | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._openrouter_client = openrouter_client
        self._asset_bundle = asset_bundle
        self._event_bus = event_bus if event_bus is not None else RunEventBus()
        self._active_tasks: dict[str, asyncio.Task[None]] = {}

    def is_run_active(self, run_id: str) -> bool:
        """Return True while a background execution or retry task is active for ``run_id``."""
        task = self._active_tasks.get(run_id)
        return task is not None and not task.done()

    def initialize_run(
        self,
        *,
        charge_sheet: ChargeSheet,
        preset_name: str,
        gate_b_enabled: bool,
        simulate_failure_role: str | None,
    ) -> str:
        """Create a QUEUED run and seed all 7 AgentOutputRecord rows in one short transaction."""
        if simulate_failure_role is not None and simulate_failure_role not in ALL_ROLE_IDS:
            raise RoleNotFoundError(
                f"Unknown simulate_failure_role {simulate_failure_role!r}; "
                f"valid roles: {list(ALL_ROLE_IDS)}."
            )

        models_config = self._asset_bundle.models_config.data
        advocate_models = {
            role_id: resolve_model_selection(
                models_config, preset_name, "advocate", role_id
            ).primary
            for role_id in ADVOCATE_ORDER
        }
        judge_models = {
            role_id: resolve_model_selection(models_config, preset_name, "judge", role_id).primary
            for role_id in JUDGE_ORDER
        }

        with session_scope(self._session_factory) as session:
            case_record = get_or_create_case(session, charge_sheet)
            run = create_run(
                session,
                case_record_id=case_record.id,
                preset_name=preset_name,
                gate_b_enabled=gate_b_enabled,
                simulate_failure_role=simulate_failure_role,
                status="QUEUED",
            )
            for role_id in ADVOCATE_ORDER:
                adv_asset = self._asset_bundle.advocates[role_id]
                upsert_agent_output(
                    session,
                    run_id=run.id,
                    stage="advocate",
                    role_id=role_id,
                    role_version=adv_asset.data.version,
                    role_sha256=adv_asset.sha256,
                    model_id=advocate_models[role_id],
                    status="QUEUED",
                    attempt_count=0,
                )
            for role_id in JUDGE_ORDER:
                judge_asset = self._asset_bundle.judges[role_id]
                upsert_agent_output(
                    session,
                    run_id=run.id,
                    stage="judge",
                    role_id=role_id,
                    role_version=judge_asset.data.version,
                    role_sha256=judge_asset.sha256,
                    model_id=judge_models[role_id],
                    status="QUEUED",
                    attempt_count=0,
                )
            return run.id

    def start_run(self, run_id: str) -> asyncio.Task[None]:
        """Launch asynchronous full-run execution, rejecting duplicate active runs."""
        if self.is_run_active(run_id):
            raise RunConflictError(f"Run {run_id!r} already has an active task.")
        with session_scope(self._session_factory) as session:
            if get_run(session, run_id) is None:
                raise RunNotFoundError(f"Run not found: {run_id!r}")
        return self._spawn_task(run_id, lambda: self._execute_full_run(run_id))

    def retry_agent(self, run_id: str, role_id: str) -> asyncio.Task[None]:
        """Retry one unfinished agent, auto-running Stage 2 if the last advocate now passes.

        FAILED agents are always retryable. Once the run is terminal nothing can still be
        executing, so an agent left QUEUED or mid-flight by a crash is retryable too.
        """
        if role_id not in ALL_ROLE_IDS:
            raise RoleNotFoundError(
                f"Unknown role_id {role_id!r}; valid roles: {list(ALL_ROLE_IDS)}."
            )
        if self.is_run_active(run_id):
            raise RunConflictError(f"Run {run_id!r} already has an active task.")

        is_judge = role_id in JUDGE_ORDER
        queued_payload: dict[str, Any]

        with session_scope(self._session_factory) as session:
            run = get_run(session, run_id)
            if run is None:
                raise RunNotFoundError(f"Run not found: {run_id!r}")

            rows = list_agent_outputs(session, run_id)
            by_role: dict[str, AgentOutputRecord] = {row.role_id: row for row in rows}
            target = by_role.get(role_id)
            if target is None:
                raise RoleNotFoundError(f"Role {role_id!r} not found in run {run_id!r}.")

            is_stranded = (
                run.status in TERMINAL_RUN_STATUSES
                and target.status in UNFINISHED_AGENT_STATUSES
            )
            if target.status != "FAILED" and not is_stranded:
                raise RunConflictError(
                    f"Role {role_id!r} has status {target.status!r} and cannot be retried."
                )

            if is_judge:
                unpassed_advocates = [
                    adv_id
                    for adv_id in ADVOCATE_ORDER
                    if adv_id not in by_role or by_role[adv_id].status != "PASSED"
                ]
                if unpassed_advocates:
                    raise RunConflictError(
                        "Cannot retry a judge before all 4 advocates have PASSED "
                        f"(unpassed: {unpassed_advocates})."
                    )

            # Preserve RunRecord.simulate_failure_role untouched for audit provenance.
            target.status = "QUEUED"
            target.error_code = None
            target.error_message = None
            target.latency_ms = None
            target.updated_at = _utcnow()
            # Leave the terminal status in the same transaction, so a crash before the task
            # starts is still found by recover_interrupted_runs().
            update_run_status(
                session, run_id, "RUNNING_STAGE_2" if is_judge else "RUNNING_STAGE_1"
            )
            queued_payload = self._build_agent_event(
                run_id=run_id,
                stage=target.stage,
                role_id=target.role_id,
                model_id=target.model_id,
                status="QUEUED",
                attempt_count=target.attempt_count,
                error_code=None,
                error_message=None,
                latency_ms=None,
            )

        self._event_bus.publish(run_id, "agent_status", queued_payload)
        return self._spawn_task(run_id, lambda: self._execute_retry(run_id, role_id))

    def retry_audit(self, run_id: str, role_id: str) -> asyncio.Task[None]:
        """Repeat one Gate B audit that failed to execute, then restore the run's status.

        An audit that passed or flagged its output is final. Repeating it would let someone
        ask again until the auditor gives the answer they want.
        """
        if role_id not in ALL_ROLE_IDS:
            raise RoleNotFoundError(
                f"Unknown role_id {role_id!r}; valid roles: {list(ALL_ROLE_IDS)}."
            )
        # Nothing below awaits, so two simultaneous requests cannot both get past the checks.
        with session_scope(self._session_factory) as session:
            run = get_run(session, run_id)
            if run is None:
                raise RunNotFoundError(f"Run not found: {run_id!r}")
            target = next(
                (row for row in list_agent_outputs(session, run_id) if row.role_id == role_id),
                None,
            )
            if target is None:
                raise RoleNotFoundError(f"Role {role_id!r} not found in run {run_id!r}.")

            audit = target.gate_b_result_json
            if audit is not None and gate_b_outcome(audit) != "FAILED":
                raise AuditAlreadyCompletedError(
                    f"The Gate B audit of {role_id!r} already finished as "
                    f"{gate_b_outcome(audit)}. A completed audit is final and cannot be retried."
                )
            if self.is_run_active(run_id):
                raise RunConflictError(f"Run {run_id!r} already has an active task.")
            if run.status not in TERMINAL_RUN_STATUSES:
                raise RunConflictError(
                    f"Run {run_id!r} has status {run.status!r}; audits can be retried only "
                    "after the run has finished."
                )
            if target.status != "PASSED" or audit is None:
                raise RunConflictError(f"Role {role_id!r} has no failed Gate B audit to retry.")

            earned_status, earned_error = run.status, run.error_message
            # The ledger keeps the failed attempt. With no stored result and a non-terminal
            # status, a crash from here on is recorded as INTERRUPTED by recovery.
            target.gate_b_result_json = None
            target.updated_at = _utcnow()
            update_run_status(session, run_id, "RUNNING_GATE_B")

        return self._spawn_task(
            run_id,
            lambda: self._execute_audit_retry(run_id, role_id, earned_status, earned_error),
        )

    async def wait_for_run(self, run_id: str) -> None:
        """Await the active task for ``run_id`` if one is currently registered."""
        task = self._active_tasks.get(run_id)
        if task is not None:
            await task

    async def shutdown(self) -> None:
        """Cancel all background runs and persist them as interrupted."""
        active = {run_id: task for run_id, task in self._active_tasks.items() if not task.done()}
        for task in active.values():
            task.cancel()
        if active:
            await asyncio.gather(*active.values(), return_exceptions=True)
        for run_id in active:
            # A task cancelled before its first step never ran its own handler.
            self._finalize_interrupted(run_id)
        self._active_tasks.clear()

    def recover_interrupted_runs(self, stale_after_seconds: float = 180.0) -> list[str]:
        """Fail runs a previous process left unfinished, returning their IDs.

        Runs updated within ``stale_after_seconds`` are skipped, because during a deploy the
        old process may still be executing them. A live run is updated at least once per model
        call, and no call may take longer than 120 seconds.
        """
        cutoff = _utcnow() - timedelta(seconds=stale_after_seconds)
        with session_scope(self._session_factory) as session:
            stale_run_ids = list(
                session.scalars(
                    select(RunRecord.id).where(
                        RunRecord.status.not_in(TERMINAL_RUN_STATUSES),
                        RunRecord.updated_at <= cutoff,
                    )
                ).all()
            )
        recovered = [run_id for run_id in stale_run_ids if not self.is_run_active(run_id)]
        for run_id in recovered:
            self._finalize_interrupted(run_id)
        if recovered:
            logger.warning("Recovered %d interrupted run(s): %s.", len(recovered), recovered)
        return recovered

    def _spawn_task(
        self,
        run_id: str,
        execute: Callable[[], Coroutine[Any, Any, None]],
    ) -> asyncio.Task[None]:
        current_task: asyncio.Task[None] | None = None

        async def _guarded() -> None:
            try:
                await execute()
            except asyncio.CancelledError:
                logger.warning("Tribunal task cancelled for run_id=%s.", run_id)
                self._finalize_interrupted(run_id)
                raise
            except Exception as exc:
                logger.exception("Unexpected orchestrator failure for run_id=%s.", run_id)
                error_code, safe_error = _public_error(exc)
                self._finalize_unfinished_run(
                    run_id, error_code=error_code, error_message=safe_error
                )
            finally:
                if self._active_tasks.get(run_id) is current_task:
                    self._active_tasks.pop(run_id, None)

        task = asyncio.create_task(_guarded(), name=f"tribunal-run-{run_id}")
        current_task = task
        self._active_tasks[run_id] = task
        return task

    def _mark_row_failed(
        self,
        row: AgentOutputRecord,
        error_code: str,
        error_message: str,
    ) -> dict[str, Any]:
        """Fail an existing row in place, keeping its attempt count and isolation proof."""
        row.status = "FAILED"
        row.error_code = error_code
        row.error_message = error_message
        row.updated_at = _utcnow()
        return self._build_agent_event(
            run_id=row.run_id,
            stage=row.stage,
            role_id=row.role_id,
            model_id=row.model_id,
            status="FAILED",
            attempt_count=row.attempt_count,
            error_code=error_code,
            error_message=error_message,
            latency_ms=row.latency_ms,
        )

    def _finalize_interrupted(self, run_id: str) -> None:
        self._finalize_unfinished_run(
            run_id, error_code="INTERRUPTED", error_message=INTERRUPTED_MESSAGE
        )

    def _finalize_unfinished_run(
        self,
        run_id: str,
        *,
        error_code: str,
        error_message: str,
    ) -> None:
        """Move a non-terminal run and its unfinished agents to a loud terminal state.

        While Stage 1 is incomplete the judges were never started, so they stay QUEUED
        behind the barrier. Audits that were due once every judge settled are recorded as
        failed, and the run keeps the status its agents earned. Never raises: callers are
        already handling a failure.
        """
        agent_events: list[dict[str, Any]] = []
        audit_events: list[dict[str, Any]] = []
        try:
            with session_scope(self._session_factory) as session:
                run = get_run(session, run_id)
                if run is None or run.status in TERMINAL_RUN_STATUSES:
                    return
                by_role = {row.role_id: row for row in list_agent_outputs(session, run_id)}
                stage1_complete = all(
                    role_id in by_role and by_role[role_id].status == "PASSED"
                    for role_id in ADVOCATE_ORDER
                )
                for role_id in JUDGE_ORDER if stage1_complete else ADVOCATE_ORDER:
                    row = by_role.get(role_id)
                    if row is None or row.status not in UNFINISHED_AGENT_STATUSES:
                        continue
                    agent_events.append(self._mark_row_failed(row, error_code, error_message))
                stage1_hit_budget = any(
                    by_role[role_id].error_code == "BUDGET_EXCEEDED"
                    for role_id in ADVOCATE_ORDER
                    if role_id in by_role
                )
                terminal_status = "BUDGET_EXCEEDED" if stage1_hit_budget else "FAILED_STAGE_1"
                run_error: str | None = error_message
                if stage1_complete:
                    terminal_status, earned_error = _stage_2_outcome(
                        {
                            role_id: (by_role[role_id].status, by_role[role_id].error_code)
                            for role_id in JUDGE_ORDER
                            if role_id in by_role
                        }
                    )
                    if not agent_events:
                        run_error = earned_error
                    # No agent was cut off, so every judge had settled and audits were due.
                    if run.gate_b_enabled and not agent_events:
                        failure = gate_b_failure(
                            self._auditor_model(run.preset_name), error_code, error_message
                        ).model_dump(mode="json")
                        for row in by_role.values():
                            if row.status == "PASSED" and row.gate_b_result_json is None:
                                row.gate_b_result_json = failure
                                audit_events.append(
                                    self._build_gate_b_event(run_id, row.role_id, failure)
                                )
                update_run_status(session, run_id, terminal_status, error_message=run_error)
        except Exception:
            logger.exception("Could not finalize run_id=%s; startup recovery will.", run_id)
            return

        for payload in agent_events:
            self._event_bus.publish(run_id, "agent_status", payload)
        for payload in audit_events:
            self._event_bus.publish(run_id, "gate_b_result", payload)
        self._emit_run_event(run_id, "run_terminal", terminal_status, run_error)

    def _load_run_context(self, run_id: str) -> _RunContext:
        with session_scope(self._session_factory) as session:
            run = get_run(session, run_id)
            if run is None:
                raise RunNotFoundError(f"Run not found: {run_id!r}")
            case_record = session.get(CaseRecord, run.case_record_id)
            if case_record is None:
                raise RunNotFoundError(f"Case record missing for run {run_id!r}.")
            charge_sheet = ChargeSheet.model_validate(case_record.payload_json)
            case_sha = case_record.case_sha256 or compute_canonical_sha256(charge_sheet)
            return _RunContext(
                run_id=run.id,
                preset_name=run.preset_name,
                gate_b_enabled=run.gate_b_enabled,
                simulate_failure_role=run.simulate_failure_role,
                charge_sheet=charge_sheet,
                case_sha256=case_sha,
            )

    def _set_run_status(
        self,
        run_id: str,
        status: str,
        *,
        error_message: str | None = None,
        terminal: bool = False,
    ) -> None:
        safe_error = _redact_optional(error_message)
        with session_scope(self._session_factory) as session:
            update_run_status(session, run_id, status, error_message=safe_error)
        event_type = "run_terminal" if terminal else "run_status"
        self._emit_run_event(run_id, event_type, status, safe_error)

    def _emit_run_event(
        self,
        run_id: str,
        event_type: str,
        status: str,
        error_message: str | None,
    ) -> None:
        self._event_bus.publish(
            run_id,
            event_type,
            {
                "run_id": run_id,
                "status": status,
                "error_message": _redact_optional(error_message),
            },
        )

    @staticmethod
    def _build_agent_event(
        *,
        run_id: str,
        stage: str,
        role_id: str,
        model_id: str,
        status: str,
        attempt_count: int,
        error_code: str | None,
        error_message: str | None,
        latency_ms: int | None,
    ) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "stage": stage,
            "role_id": role_id,
            "model_id": model_id,
            "status": status,
            "attempt_count": attempt_count,
            "error_code": error_code,
            "error_message": _redact_optional(error_message),
            "latency_ms": latency_ms,
        }

    def _persist_and_emit_agent(
        self,
        *,
        run_id: str,
        stage: str,
        role_id: str,
        role_version: str,
        role_sha256: str,
        model_id: str,
        status: str,
        attempt_count: int,
        raw_response_text: str | None = None,
        parsed_output_json: dict[str, Any] | None = None,
        gate_a_result_json: dict[str, Any] | None = None,
        gate_b_result_json: dict[str, Any] | None = None,
        isolation_proof_json: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        latency_ms: int | None = None,
    ) -> None:
        safe_error = _redact_optional(error_message)
        with session_scope(self._session_factory) as session:
            upsert_agent_output(
                session,
                run_id=run_id,
                stage=stage,
                role_id=role_id,
                role_version=role_version,
                role_sha256=role_sha256,
                model_id=model_id,
                status=status,
                attempt_count=attempt_count,
                raw_response_text=sanitize_text_for_db(raw_response_text),
                parsed_output_json=sanitize_text_for_db(parsed_output_json),
                gate_a_result_json=sanitize_text_for_db(gate_a_result_json),
                gate_b_result_json=sanitize_text_for_db(gate_b_result_json),
                isolation_proof_json=isolation_proof_json,
                error_code=error_code,
                error_message=safe_error,
                latency_ms=latency_ms,
            )
        self._event_bus.publish(
            run_id,
            "agent_status",
            self._build_agent_event(
                run_id=run_id,
                stage=stage,
                role_id=role_id,
                model_id=model_id,
                status=status,
                attempt_count=attempt_count,
                error_code=error_code,
                error_message=safe_error,
                latency_ms=latency_ms,
            ),
        )

    def _snapshot_stage_rows(
        self,
        run_id: str,
        role_ids: Sequence[str],
    ) -> dict[str, _AgentRowSnapshot]:
        target_set = set(role_ids)
        with session_scope(self._session_factory) as session:
            rows = list_agent_outputs(session, run_id)
            return {
                row.role_id: _AgentRowSnapshot(
                    role_id=row.role_id,
                    status=row.status,
                    error_code=row.error_code,
                    parsed_output_json=(
                        dict(row.parsed_output_json)
                        if row.parsed_output_json is not None
                        else None
                    ),
                )
                for row in rows
                if row.role_id in target_set
            }

    async def _execute_full_run(self, run_id: str) -> None:
        ctx = self._load_run_context(run_id)
        self._set_run_status(run_id, "RUNNING_STAGE_1", error_message=None, terminal=False)

        await self._run_agents(
            run_id,
            {
                role_id: self._execute_advocate(ctx, role_id, skip_simulation=False)
                for role_id in ADVOCATE_ORDER
            },
        )
        await self._check_stage1_and_maybe_run_stage2(ctx)

    async def _execute_retry(self, run_id: str, role_id: str) -> None:
        ctx = self._load_run_context(run_id)
        if role_id in ADVOCATE_ORDER:
            self._set_run_status(run_id, "RUNNING_STAGE_1", error_message=None, terminal=False)
            await self._run_agents(
                run_id,
                {role_id: self._execute_advocate(ctx, role_id, skip_simulation=True)},
            )
            await self._check_stage1_and_maybe_run_stage2(ctx)
            return

        advocate_briefs = self._reconstruct_verified_briefs(ctx.run_id)
        if advocate_briefs is None:
            return
        await self._execute_stage_2(
            ctx,
            advocate_briefs,
            judge_role_ids=(role_id,),
            skip_simulation_role=role_id,
        )

    async def _execute_audit_retry(
        self, run_id: str, role_id: str, earned_status: str, earned_error: str | None
    ) -> None:
        await self._run_gate_b(self._load_run_context(run_id), only_role_id=role_id)
        self._set_run_status(run_id, earned_status, error_message=earned_error, terminal=True)

    async def _run_agents(
        self,
        run_id: str,
        agents: Mapping[str, Coroutine[Any, Any, None]],
    ) -> None:
        """Run agents concurrently and turn every escaped exception into a FAILED row."""
        outcomes = await asyncio.gather(*agents.values(), return_exceptions=True)
        for role_id, outcome in zip(agents, outcomes, strict=True):
            if isinstance(outcome, Exception):
                self._persist_escaped_failure(run_id, role_id, outcome)
            elif isinstance(outcome, BaseException):
                raise outcome

    def _persist_escaped_failure(self, run_id: str, role_id: str, exc: Exception) -> None:
        """Record an agent whose own result could not be saved, omitting the raw text."""
        logger.error(
            "Could not persist result for role_id=%s run_id=%s.",
            role_id,
            run_id,
            exc_info=exc,
        )
        message = (
            DB_ERROR_MESSAGE
            if isinstance(exc, SQLAlchemyError)
            else f"Failed to persist agent result ({type(exc).__name__})."
        )
        with session_scope(self._session_factory) as session:
            events = [
                self._mark_row_failed(row, "PERSISTENCE_ERROR", message)
                for row in list_agent_outputs(session, run_id)
                if row.role_id == role_id
            ]
        for payload in events:
            self._event_bus.publish(run_id, "agent_status", payload)

    def _primary_model(
        self, ctx: _RunContext, stage: Literal["advocate", "judge"], role_id: str
    ) -> str:
        return resolve_model_selection(
            self._asset_bundle.models_config.data, ctx.preset_name, stage, role_id
        ).primary

    def _reconstruct_verified_briefs(self, run_id: str) -> dict[str, AdvocateBrief] | None:
        advocate_rows = self._snapshot_stage_rows(run_id, ADVOCATE_ORDER)
        briefs: dict[str, AdvocateBrief] = {}
        try:
            for adv_id in ADVOCATE_ORDER:
                row = advocate_rows.get(adv_id)
                if row is None or row.status != "PASSED" or row.parsed_output_json is None:
                    raise ValueError(f"Advocate {adv_id!r} missing verified PASSED brief.")
                briefs[adv_id] = AdvocateBrief.model_validate(row.parsed_output_json)
        except Exception as exc:
            logger.exception("Failed to reconstruct Stage 1 briefs from DB for run_id=%s.", run_id)
            safe_error = f"Stage 1 brief reconstruction failed: {_public_error(exc)[1]}"
            self._set_run_status(run_id, "FAILED_STAGE_1", error_message=safe_error, terminal=True)
            return None
        return briefs

    async def _check_stage1_and_maybe_run_stage2(self, ctx: _RunContext) -> None:
        advocate_rows = self._snapshot_stage_rows(ctx.run_id, ADVOCATE_ORDER)
        failed_roles = [
            adv_id
            for adv_id in ADVOCATE_ORDER
            if adv_id not in advocate_rows or advocate_rows[adv_id].status != "PASSED"
        ]
        if failed_roles:
            any_budget_exceeded = any(
                adv_id in advocate_rows and advocate_rows[adv_id].error_code == "BUDGET_EXCEEDED"
                for adv_id in failed_roles
            )
            if any_budget_exceeded:
                terminal_status = "BUDGET_EXCEEDED"
                err_msg = (
                    "Stage 1 halted due to budget cap exceeded "
                    f"(roles: {', '.join(failed_roles)})."
                )
            else:
                terminal_status = "FAILED_STAGE_1"
                err_msg = (
                    "Stage 1 barrier blocked Stage 2 "
                    f"(failed roles: {', '.join(failed_roles)})."
                )
            self._set_run_status(ctx.run_id, terminal_status, error_message=err_msg, terminal=True)
            return

        advocate_briefs = self._reconstruct_verified_briefs(ctx.run_id)
        if advocate_briefs is None:
            return

        await self._execute_stage_2(
            ctx,
            advocate_briefs,
            judge_role_ids=JUDGE_ORDER,
            skip_simulation_role=None,
        )

    async def _execute_stage_2(
        self,
        ctx: _RunContext,
        advocate_briefs: dict[str, AdvocateBrief],
        *,
        judge_role_ids: Sequence[str],
        skip_simulation_role: str | None,
    ) -> None:
        self._set_run_status(ctx.run_id, "RUNNING_STAGE_2", error_message=None, terminal=False)

        await self._run_agents(
            ctx.run_id,
            {
                role_id: self._execute_judge(
                    ctx,
                    role_id,
                    advocate_briefs,
                    skip_simulation=(skip_simulation_role == role_id),
                )
                for role_id in judge_role_ids
            },
        )

        judge_rows = self._snapshot_stage_rows(ctx.run_id, JUDGE_ORDER)
        # Decided before the audits start, so no audit can change it.
        terminal_status, err_msg = _stage_2_outcome(
            {judge_id: (row.status, row.error_code) for judge_id, row in judge_rows.items()}
        )
        await self._run_gate_b(ctx)
        self._set_run_status(ctx.run_id, terminal_status, error_message=err_msg, terminal=True)

    async def _run_gate_b(self, ctx: _RunContext, *, only_role_id: str | None = None) -> None:
        """Audit every PASSED output that has no audit yet, all at once.

        ``only_role_id`` limits the pass to one output, for an audit retry.

        Runs only after the judges have settled, so audits never compete with judges in the
        same Stage 2 pass. Audit spend still counts toward the run cap that a later judge
        retry shares, and toward the daily and lifetime caps that concurrent runs share.
        """
        if not ctx.gate_b_enabled:
            return
        with session_scope(self._session_factory) as session:
            targets = {
                row.role_id: dict(row.parsed_output_json)
                for row in list_agent_outputs(session, ctx.run_id)
                if row.status == "PASSED"
                and row.parsed_output_json is not None
                and row.gate_b_result_json is None
                and only_role_id in (None, row.role_id)
            }
        if not targets:
            return
        self._set_run_status(ctx.run_id, "RUNNING_GATE_B", error_message=None, terminal=False)
        outcomes = await asyncio.gather(
            *(self._audit_output(ctx, role_id, payload) for role_id, payload in targets.items()),
            return_exceptions=True,
        )
        for role_id, outcome in zip(targets, outcomes, strict=True):
            if isinstance(outcome, Exception):
                logger.error(
                    "Could not save the Gate B result for role_id=%s run_id=%s.",
                    role_id,
                    ctx.run_id,
                    exc_info=outcome,
                )
                self._persist_gate_b_result(
                    ctx.run_id,
                    role_id,
                    gate_b_failure(
                        self._auditor_model(ctx.preset_name), *_public_error(outcome)
                    ),
                )
            elif isinstance(outcome, BaseException):
                raise outcome

    async def _audit_output(
        self, ctx: _RunContext, role_id: str, payload: dict[str, Any]
    ) -> None:
        """Audit one output. The client receives that output and its own role, nothing else."""
        try:
            if role_id in ADVOCATE_ORDER:
                result = await self._openrouter_client.audit_advocate(
                    ctx.charge_sheet,
                    self._asset_bundle.advocates[role_id].data,
                    AdvocateBrief.model_validate(payload),
                    preset_name=ctx.preset_name,
                    run_id=ctx.run_id,
                )
            else:
                result = await self._openrouter_client.audit_judge(
                    ctx.charge_sheet,
                    self._asset_bundle.judges[role_id].data,
                    JudgeRuling.model_validate(payload),
                    preset_name=ctx.preset_name,
                    run_id=ctx.run_id,
                )
        except Exception as exc:
            logger.exception(
                "Unexpected Gate B error for role_id=%s run_id=%s.", role_id, ctx.run_id
            )
            result = gate_b_failure(self._auditor_model(ctx.preset_name), *_public_error(exc))
        self._persist_gate_b_result(ctx.run_id, role_id, result)

    def _persist_gate_b_result(self, run_id: str, role_id: str, result: GateBResult) -> None:
        result_json = sanitize_text_for_db(result.model_dump(mode="json"))
        with session_scope(self._session_factory) as session:
            saved = set_gate_b_result(
                session, run_id=run_id, role_id=role_id, result_json=result_json
            )
        if not saved:
            logger.error(
                "Dropped a Gate B result: role_id=%s run_id=%s is no longer PASSED.",
                role_id,
                run_id,
            )
            return
        self._event_bus.publish(
            run_id, "gate_b_result", self._build_gate_b_event(run_id, role_id, result_json)
        )

    @staticmethod
    def _build_gate_b_event(
        run_id: str, role_id: str, result_json: dict[str, Any]
    ) -> dict[str, Any]:
        return {"run_id": run_id, "role_id": role_id, "gate_b_result": result_json}

    def _auditor_model(self, preset_name: str) -> str:
        """Name the configured auditor for a failure record, without raising."""
        try:
            return resolve_model_selection(
                self._asset_bundle.models_config.data,
                preset_name,
                "gate_b_auditor",
                gate_b_ledger_role_id(""),
            ).primary
        except OpenRouterConfigError:
            return "unresolved"

    def _make_status_callback(
        self,
        *,
        run_id: str,
        stage: str,
        role_id: str,
        role_version: str,
        role_sha256: str,
        model_id: str,
        proof: dict[str, Any],
        last_emitted: list[tuple[str, int]],
    ) -> Callable[[str, int], None]:
        def _on_status(status: str, attempt: int) -> None:
            key = (status, attempt)
            if last_emitted[0] == key:
                return
            last_emitted[0] = key
            self._persist_and_emit_agent(
                run_id=run_id,
                stage=stage,
                role_id=role_id,
                role_version=role_version,
                role_sha256=role_sha256,
                model_id=model_id,
                status=status,
                attempt_count=attempt,
                isolation_proof_json=proof,
            )

        return _on_status

    def _persist_agent_call_result(
        self,
        *,
        run_id: str,
        stage: str,
        role_sha256: str,
        proof: dict[str, Any],
        result: AgentCallResult[AdvocateBrief] | AgentCallResult[JudgeRuling],
    ) -> None:
        parsed_json = (
            result.parsed_output.model_dump(mode="json")
            if result.parsed_output is not None
            else None
        )
        gate_a_json = (
            result.gate_a_result.model_dump(mode="json")
            if result.gate_a_result is not None
            else None
        )
        self._persist_and_emit_agent(
            run_id=run_id,
            stage=stage,
            role_id=result.role_id,
            role_version=result.role_version,
            role_sha256=role_sha256,
            model_id=result.model_id,
            status=result.status,
            attempt_count=result.attempt_count,
            raw_response_text=result.raw_response_text,
            parsed_output_json=parsed_json,
            gate_a_result_json=gate_a_json,
            gate_b_result_json=None,
            isolation_proof_json=proof,
            error_code=result.error_code,
            error_message=result.error_message,
            latency_ms=result.total_latency_ms,
        )

    async def _execute_advocate(
        self,
        ctx: _RunContext,
        role_id: str,
        *,
        skip_simulation: bool,
    ) -> None:
        role_asset = self._asset_bundle.advocates[role_id]
        model_id = self._primary_model(ctx, "advocate", role_id)
        proof = dict(
            build_advocate_isolation_proof(
                ctx.charge_sheet,
                role_asset.data,
                case_sha256=ctx.case_sha256,
                role_sha256=role_asset.sha256,
            )
        )

        if not skip_simulation and ctx.simulate_failure_role == role_id:
            self._persist_and_emit_agent(
                run_id=ctx.run_id,
                stage="advocate",
                role_id=role_id,
                role_version=role_asset.data.version,
                role_sha256=role_asset.sha256,
                model_id=model_id,
                status="FAILED",
                attempt_count=0,
                isolation_proof_json=proof,
                error_code="SIMULATED_FAILURE",
                error_message="Simulated failure triggered via test mode.",
                latency_ms=0,
            )
            return

        last_emitted: list[tuple[str, int]] = [("RUNNING", 0)]
        self._persist_and_emit_agent(
            run_id=ctx.run_id,
            stage="advocate",
            role_id=role_id,
            role_version=role_asset.data.version,
            role_sha256=role_asset.sha256,
            model_id=model_id,
            status="RUNNING",
            attempt_count=0,
            isolation_proof_json=proof,
        )
        on_status = self._make_status_callback(
            run_id=ctx.run_id,
            stage="advocate",
            role_id=role_id,
            role_version=role_asset.data.version,
            role_sha256=role_asset.sha256,
            model_id=model_id,
            proof=proof,
            last_emitted=last_emitted,
        )

        try:
            result = await self._openrouter_client.call_advocate(
                ctx.charge_sheet,
                role_asset.data,
                preset_name=ctx.preset_name,
                run_id=ctx.run_id,
                on_status=on_status,
            )
        except BudgetExceededError as exc:
            self._persist_and_emit_agent(
                run_id=ctx.run_id,
                stage="advocate",
                role_id=role_id,
                role_version=role_asset.data.version,
                role_sha256=role_asset.sha256,
                model_id=model_id,
                status="FAILED",
                attempt_count=last_emitted[0][1],
                isolation_proof_json=proof,
                error_code="BUDGET_EXCEEDED",
                error_message=redact_secrets(str(exc)),
                latency_ms=0,
            )
            return
        except Exception as exc:
            error_code, safe_error = _public_error(exc)
            logger.exception(
                "Unexpected error executing advocate role_id=%s run_id=%s.",
                role_id,
                ctx.run_id,
            )
            self._persist_and_emit_agent(
                run_id=ctx.run_id,
                stage="advocate",
                role_id=role_id,
                role_version=role_asset.data.version,
                role_sha256=role_asset.sha256,
                model_id=model_id,
                status="FAILED",
                attempt_count=last_emitted[0][1],
                isolation_proof_json=proof,
                error_code=error_code,
                error_message=safe_error,
                latency_ms=None,
            )
            return

        self._persist_agent_call_result(
            run_id=ctx.run_id,
            stage="advocate",
            role_sha256=role_asset.sha256,
            proof=proof,
            result=result,
        )

    async def _execute_judge(
        self,
        ctx: _RunContext,
        role_id: str,
        advocate_briefs: dict[str, AdvocateBrief],
        *,
        skip_simulation: bool,
    ) -> None:
        role_asset = self._asset_bundle.judges[role_id]
        model_id = self._primary_model(ctx, "judge", role_id)
        proof = dict(
            build_judge_isolation_proof(
                ctx.charge_sheet,
                advocate_briefs,
                role_asset.data,
                case_sha256=ctx.case_sha256,
                role_sha256=role_asset.sha256,
            )
        )

        if not skip_simulation and ctx.simulate_failure_role == role_id:
            self._persist_and_emit_agent(
                run_id=ctx.run_id,
                stage="judge",
                role_id=role_id,
                role_version=role_asset.data.version,
                role_sha256=role_asset.sha256,
                model_id=model_id,
                status="FAILED",
                attempt_count=0,
                isolation_proof_json=proof,
                error_code="SIMULATED_FAILURE",
                error_message="Simulated failure triggered via test mode.",
                latency_ms=0,
            )
            return

        last_emitted: list[tuple[str, int]] = [("RUNNING", 0)]
        self._persist_and_emit_agent(
            run_id=ctx.run_id,
            stage="judge",
            role_id=role_id,
            role_version=role_asset.data.version,
            role_sha256=role_asset.sha256,
            model_id=model_id,
            status="RUNNING",
            attempt_count=0,
            isolation_proof_json=proof,
        )
        on_status = self._make_status_callback(
            run_id=ctx.run_id,
            stage="judge",
            role_id=role_id,
            role_version=role_asset.data.version,
            role_sha256=role_asset.sha256,
            model_id=model_id,
            proof=proof,
            last_emitted=last_emitted,
        )

        try:
            result = await self._openrouter_client.call_judge(
                ctx.charge_sheet,
                advocate_briefs,
                role_asset.data,
                preset_name=ctx.preset_name,
                run_id=ctx.run_id,
                on_status=on_status,
            )
        except BudgetExceededError as exc:
            self._persist_and_emit_agent(
                run_id=ctx.run_id,
                stage="judge",
                role_id=role_id,
                role_version=role_asset.data.version,
                role_sha256=role_asset.sha256,
                model_id=model_id,
                status="FAILED",
                attempt_count=last_emitted[0][1],
                isolation_proof_json=proof,
                error_code="BUDGET_EXCEEDED",
                error_message=redact_secrets(str(exc)),
                latency_ms=0,
            )
            return
        except Exception as exc:
            error_code, safe_error = _public_error(exc)
            logger.exception(
                "Unexpected error executing judge role_id=%s run_id=%s.",
                role_id,
                ctx.run_id,
            )
            self._persist_and_emit_agent(
                run_id=ctx.run_id,
                stage="judge",
                role_id=role_id,
                role_version=role_asset.data.version,
                role_sha256=role_asset.sha256,
                model_id=model_id,
                status="FAILED",
                attempt_count=last_emitted[0][1],
                isolation_proof_json=proof,
                error_code=error_code,
                error_message=safe_error,
                latency_ms=None,
            )
            return

        self._persist_agent_call_result(
            run_id=ctx.run_id,
            stage="judge",
            role_sha256=role_asset.sha256,
            proof=proof,
            result=result,
        )
