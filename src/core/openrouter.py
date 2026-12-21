"""Async OpenRouter client with budget guards, fallback routing, and 1-to-1 ledger logging."""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar

import httpx
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from src.core.assets import load_models_config
from src.core.context_builder import build_advocate_messages, build_judge_messages
from src.core.gate_a import (
    GateAResult,
    GateAViolation,
    parse_and_validate_advocate,
    parse_and_validate_judge,
)
from src.core.logging import get_logger, redact_secrets
from src.core.schemas import (
    AdvocateBrief,
    AdvocateRole,
    ChargeSheet,
    JudgeRole,
    JudgeRuling,
    ModelsConfig,
    ModelSelection,
)
from src.db.repository import SpendSummary, get_spend_summary, record_ledger_entry
from src.db.session import session_scope

logger = get_logger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)
TResult = TypeVar("TResult")
StageType = Literal["advocate", "judge", "gate_b_auditor"]

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 502, 503, 504})
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterError(Exception):
    """Base exception for loud OpenRouter client failures."""

    def __init__(self, message: str, error_code: str = "OPENROUTER_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


class BudgetExceededError(OpenRouterError):
    """Raised when pre-call budget guard detects spend >= 100% of any cap."""

    def __init__(
        self,
        message: str,
        summary: SpendSummary,
        exceeded_caps: tuple[str, ...] | None = None,
        error_code: str = "BUDGET_EXCEEDED",
    ) -> None:
        super().__init__(message, error_code=error_code)
        self.summary = summary
        self.exceeded_caps = (
            exceeded_caps if exceeded_caps is not None else summary.exceeded_caps
        )


class OpenRouterConfigError(OpenRouterError):
    """Raised for missing credentials, invalid presets, or invalid client configuration."""

    def __init__(
        self, message: str, error_code: str = "OPENROUTER_CONFIG_ERROR"
    ) -> None:
        super().__init__(message, error_code=error_code)


class OpenRouterTransportError(OpenRouterError):
    """Raised when OpenRouter HTTP transport, timeout, or status code fails."""

    def __init__(
        self,
        message: str,
        error_code: str = "OPENROUTER_TRANSPORT_ERROR",
        *,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code)
        self.status_code = status_code


class OpenRouterResponseError(OpenRouterError):
    """Raised when an HTTP 200 OpenRouter payload contains an error or empty/invalid data."""

    def __init__(
        self, message: str, error_code: str = "OPENROUTER_RESPONSE_ERROR"
    ) -> None:
        super().__init__(message, error_code=error_code)


@dataclass(frozen=True)
class RawLLMResponse:
    """Normalized low-level completion result from a single successful HTTP response."""

    content: str
    model_id: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    fallback_used: bool
    http_attempts: int


@dataclass(frozen=True)
class AgentCallResult(Generic[TModel]):
    """Final outcome of an Advocate or Judge call including Gate A validation and totals."""

    status: Literal["PASSED", "FAILED"]
    role_id: str
    role_version: str
    model_id: str
    attempt_count: int
    parsed_output: TModel | None
    gate_a_result: GateAResult | None
    raw_response_text: str | None
    total_tokens_in: int
    total_tokens_out: int
    total_cost_usd: float
    total_latency_ms: int
    error_code: str | None
    error_message: str | None
    budget_alert_triggered: bool


class _AttemptFailure(Exception):
    """Internal wrapper carrying exact attempt billing/latency metadata for AgentCallResult."""

    def __init__(
        self,
        cause: OpenRouterTransportError | OpenRouterResponseError,
        *,
        model_id: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        total_latency_ms: int,
        budget_alert_triggered: bool,
    ) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.model_id = model_id
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.cost_usd = cost_usd
        self.total_latency_ms = total_latency_ms
        self.budget_alert_triggered = budget_alert_triggered


@dataclass(frozen=True)
class _SingleHttpOutcome:
    """Result of one outbound HTTP request before retry/fallback or Gate A handling."""

    raw: RawLLMResponse | None = None
    error: OpenRouterTransportError | OpenRouterResponseError | None = None
    retryable: bool = False
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


def resolve_model_selection(
    models_config: ModelsConfig,
    preset_name: str,
    stage: StageType,
    role_id: str,
) -> ModelSelection:
    """Resolve primary and fallback model slugs from ``models_config`` without hardcoding."""
    preset = models_config.presets.get(preset_name)
    if preset is None:
        raise OpenRouterConfigError(
            f"Unknown model preset {preset_name!r}; "
            f"available presets: {sorted(models_config.presets)}.",
            error_code="UNKNOWN_MODEL_PRESET",
        )

    override = preset.role_overrides.get(role_id)
    if override is not None:
        return override

    if stage == "advocate":
        return preset.advocate
    if stage == "judge":
        return preset.judge
    if stage == "gate_b_auditor":
        return preset.gate_b_auditor

    raise OpenRouterConfigError(
        f"Unsupported model stage: {stage!r}.",
        error_code="UNKNOWN_STAGE",
    )


def _coerce_non_negative_int(value: Any, *, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and math.isfinite(value):
        return max(0, int(value))
    if isinstance(value, str):
        try:
            return max(0, int(value.strip()))
        except ValueError:
            return default
    return default


def _extract_usage(
    payload: Mapping[str, Any],
    *,
    role_id: str,
    model_id: str,
    warn_on_missing_cost: bool,
) -> tuple[int, int, float]:
    usage_raw = payload.get("usage")
    usage: Mapping[str, Any] = usage_raw if isinstance(usage_raw, Mapping) else {}

    raw_in = usage.get("prompt_tokens")
    if raw_in is None:
        raw_in = usage.get("input_tokens")
    tokens_in = _coerce_non_negative_int(raw_in, default=0)

    raw_out = usage.get("completion_tokens")
    if raw_out is None:
        raw_out = usage.get("output_tokens")
    tokens_out = _coerce_non_negative_int(raw_out, default=0)

    raw_cost = usage.get("cost")
    if raw_cost is None:
        if warn_on_missing_cost:
            logger.warning(
                "OpenRouter response missing usage.cost for role=%s model=%s; "
                "defaulting cost_usd=0.0.",
                role_id,
                model_id,
            )
        return tokens_in, tokens_out, 0.0

    if isinstance(raw_cost, bool):
        if warn_on_missing_cost:
            logger.warning(
                "OpenRouter response had boolean usage.cost=%r for role=%s model=%s; "
                "defaulting cost_usd=0.0.",
                raw_cost,
                role_id,
                model_id,
            )
        return tokens_in, tokens_out, 0.0

    try:
        cost_usd = float(raw_cost)
    except (TypeError, ValueError):
        if warn_on_missing_cost:
            logger.warning(
                "OpenRouter response had invalid usage.cost=%r for role=%s model=%s; "
                "defaulting cost_usd=0.0.",
                raw_cost,
                role_id,
                model_id,
            )
        return tokens_in, tokens_out, 0.0

    if not math.isfinite(cost_usd) or cost_usd < 0.0:
        if warn_on_missing_cost:
            logger.warning(
                "OpenRouter response had out-of-range usage.cost=%r for role=%s model=%s; "
                "defaulting cost_usd=0.0.",
                raw_cost,
                role_id,
                model_id,
            )
        return tokens_in, tokens_out, 0.0

    return tokens_in, tokens_out, cost_usd


def _extract_http_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return redact_secrets(text[:300]) if text else ""

    if isinstance(payload, Mapping) and payload.get("error") is not None:
        err = payload["error"]
        if isinstance(err, Mapping):
            msg = err.get("message") or err
            return redact_secrets(str(msg)[:300])
        return redact_secrets(str(err)[:300])
    return redact_secrets(json.dumps(payload, ensure_ascii=False)[:300])


def _extract_content_from_http_200(payload: Mapping[str, Any]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise OpenRouterResponseError(
            "OpenRouter HTTP 200 payload missing non-empty 'choices' list.",
            error_code="MISSING_CHOICES",
        )
    first_choice = choices[0]
    if not isinstance(first_choice, Mapping):
        raise OpenRouterResponseError(
            "OpenRouter HTTP 200 payload has invalid choices[0] entry.",
            error_code="INVALID_CHOICES",
        )
    message = first_choice.get("message")
    if not isinstance(message, Mapping):
        raise OpenRouterResponseError(
            "OpenRouter HTTP 200 payload missing choices[0].message object.",
            error_code="MISSING_MESSAGE",
        )
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise OpenRouterResponseError(
            "OpenRouter HTTP 200 payload has empty choices[0].message.content.",
            error_code="EMPTY_RESPONSE_CONTENT",
        )
    return content


def _build_gate_a_retry_messages(
    base_messages: Sequence[dict[str, str]],
    violations: Sequence[GateAViolation],
) -> list[dict[str, str]]:
    """Build retry prompt appending ONLY exact Gate A violation lines (no assistant echo)."""
    violation_lines = "\n".join(
        f"- [{violation.code}] {violation.field}: {violation.message}"
        for violation in violations
    )
    feedback = (
        "Your previous JSON response failed deterministic Gate A validation.\n"
        "Fix all listed violations and return only a complete valid JSON object:\n"
        f"{violation_lines}"
    )
    return [*base_messages, {"role": "user", "content": feedback}]


class OpenRouterClient:
    """Async OpenRouter HTTP client enforcing budget guards, fallback, and ledger accuracy."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        session: Session | None = None,
        models_config: ModelsConfig | None = None,
        api_key: str | None = None,
        base_url: str = DEFAULT_OPENROUTER_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        advocate_timeout_s: float = 45.0,
        judge_timeout_s: float = 60.0,
        gate_b_timeout_s: float = 30.0,
        max_tokens: int = 4096,
        advocate_temperature: float = 0.3,
        judge_temperature: float = 0.1,
    ) -> None:
        self._session_factory = session_factory
        self._session = session
        self.models_config = (
            models_config if models_config is not None else load_models_config().data
        )
        raw_key = os.environ.get("OPENROUTER_API_KEY", "") if api_key is None else api_key
        self._api_key = raw_key.strip()
        self.base_url = base_url.rstrip("/")
        self._transport = transport
        self.advocate_timeout_s = advocate_timeout_s
        self.judge_timeout_s = judge_timeout_s
        self.gate_b_timeout_s = gate_b_timeout_s
        self.max_tokens = max_tokens
        self.advocate_temperature = advocate_temperature
        self.judge_temperature = judge_temperature

    def _with_db_session(self, fn: Callable[[Session], TResult]) -> TResult:
        if self._session_factory is not None:
            with session_scope(self._session_factory) as db_session:
                return fn(db_session)
        if self._session is not None:
            return fn(self._session)
        raise OpenRouterConfigError(
            "OpenRouterClient requires either session_factory or session "
            "for budget and ledger persistence.",
            error_code="MISSING_DB_SESSION",
        )

    def _check_budget_guard(
        self,
        *,
        run_id: str | None,
        role_id: str,
        role_version: str,
        model_id: str,
    ) -> bool:
        def _inspect(db_session: Session) -> tuple[SpendSummary, bool]:
            summary = get_spend_summary(
                db_session, self.models_config.budget, run_id=run_id
            )
            if summary.cap_exceeded:
                record_ledger_entry(
                    db_session,
                    run_id=run_id,
                    role_id=role_id,
                    role_version=role_version,
                    model_id=model_id,
                    tokens_in=0,
                    tokens_out=0,
                    cost_usd=0.0,
                    latency_ms=0,
                    status="BUDGET_BLOCKED",
                    error_code="BUDGET_EXCEEDED",
                )
            return summary, summary.alert_triggered

        summary, alert_triggered = self._with_db_session(_inspect)
        if alert_triggered:
            logger.warning(
                "Budget alert threshold (>=%d%%) reached for caps=%s "
                "(run=$%.4f/$%.4f, daily=$%.4f/$%.4f, lifetime=$%.4f/$%.4f).",
                summary.alert_pct,
                list(summary.alert_caps),
                summary.run_spend_usd,
                summary.max_run_cost_usd,
                summary.daily_spend_usd,
                summary.daily_system_cap_usd,
                summary.lifetime_spend_usd,
                summary.lifetime_system_cap_usd,
            )

        if summary.cap_exceeded:
            raise BudgetExceededError(
                (
                    f"Budget cap exceeded for {list(summary.exceeded_caps)} "
                    f"(run=${summary.run_spend_usd:.4f}/${summary.max_run_cost_usd:.4f}, "
                    f"daily=${summary.daily_spend_usd:.4f}/${summary.daily_system_cap_usd:.4f}, "
                    f"lifetime=${summary.lifetime_spend_usd:.4f}/${summary.lifetime_system_cap_usd:.4f})."
                ),
                summary=summary,
                exceeded_caps=summary.exceeded_caps,
            )
        return alert_triggered

    def _record_ledger(
        self,
        *,
        run_id: str | None,
        role_id: str,
        role_version: str,
        model_id: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        latency_ms: int,
        status: Literal["SUCCEEDED", "RETRIED", "FAILED", "BUDGET_BLOCKED"],
        error_code: str | None,
    ) -> None:
        self._with_db_session(
            lambda db_session: record_ledger_entry(
                db_session,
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
            )
        )

    async def _send_single_http_request(
        self,
        *,
        messages: Sequence[dict[str, str]],
        model_id: str,
        role_id: str,
        temperature: float,
        timeout_s: float,
        max_tokens: int,
        fallback_used: bool,
        http_attempts: int,
    ) -> _SingleHttpOutcome:
        if not self._api_key and self._transport is None:
            raise OpenRouterConfigError(
                "OPENROUTER_API_KEY is missing or empty.",
                error_code="MISSING_API_KEY",
            )

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Title": "The Tribunal",
        }
        request_body: dict[str, Any] = {
            "model": model_id,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "usage": {"include": True},
        }
        endpoint = f"{self.base_url}/chat/completions"

        started_at = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_s),
                transport=self._transport,
            ) as client:
                response = await client.post(endpoint, headers=headers, json=request_body)
        except httpx.TimeoutException as exc:
            latency_ms = max(0, int(round((time.perf_counter() - started_at) * 1000)))
            safe_msg = redact_secrets(str(exc))
            return _SingleHttpOutcome(
                error=OpenRouterTransportError(
                    f"OpenRouter request timed out after {timeout_s}s "
                    f"for model {model_id}: {safe_msg}",
                    error_code="OPENROUTER_TIMEOUT",
                ),
                retryable=True,
                latency_ms=latency_ms,
            )
        except httpx.TransportError as exc:
            latency_ms = max(0, int(round((time.perf_counter() - started_at) * 1000)))
            safe_msg = redact_secrets(str(exc))
            return _SingleHttpOutcome(
                error=OpenRouterTransportError(
                    f"OpenRouter transport error for model {model_id}: {safe_msg}",
                    error_code="OPENROUTER_TRANSPORT_ERROR",
                ),
                retryable=True,
                latency_ms=latency_ms,
            )

        latency_ms = max(0, int(round((time.perf_counter() - started_at) * 1000)))
        if response.status_code != 200:
            detail = _extract_http_error_detail(response)
            detail_suffix = f": {detail}" if detail else ""
            return _SingleHttpOutcome(
                error=OpenRouterTransportError(
                    f"OpenRouter returned HTTP {response.status_code} "
                    f"for model {model_id}{detail_suffix}",
                    error_code=f"HTTP_{response.status_code}",
                    status_code=response.status_code,
                ),
                retryable=response.status_code in RETRYABLE_STATUS_CODES,
                latency_ms=latency_ms,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            return _SingleHttpOutcome(
                error=OpenRouterResponseError(
                    f"OpenRouter HTTP 200 body is not valid JSON for model {model_id}: {exc}",
                    error_code="INVALID_RESPONSE_JSON",
                ),
                retryable=False,
                latency_ms=latency_ms,
            )

        if not isinstance(payload, Mapping):
            return _SingleHttpOutcome(
                error=OpenRouterResponseError(
                    f"OpenRouter HTTP 200 JSON root must be an object for model {model_id}.",
                    error_code="INVALID_RESPONSE_PAYLOAD",
                ),
                retryable=False,
                latency_ms=latency_ms,
            )

        if "error" in payload and payload["error"] is not None:
            tokens_in, tokens_out, cost_usd = _extract_usage(
                payload,
                role_id=role_id,
                model_id=model_id,
                warn_on_missing_cost=False,
            )
            err_obj = payload["error"]
            err_msg = (
                str(err_obj.get("message") or err_obj)
                if isinstance(err_obj, Mapping)
                else str(err_obj)
            )
            return _SingleHttpOutcome(
                error=OpenRouterResponseError(
                    f"OpenRouter API error payload for model {model_id}: {redact_secrets(err_msg)}",
                    error_code="OPENROUTER_API_ERROR",
                ),
                retryable=False,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
            )

        tokens_in, tokens_out, cost_usd = _extract_usage(
            payload,
            role_id=role_id,
            model_id=model_id,
            warn_on_missing_cost=True,
        )

        try:
            content = _extract_content_from_http_200(payload)
        except OpenRouterResponseError as exc:
            return _SingleHttpOutcome(
                error=exc,
                retryable=False,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
            )

        return _SingleHttpOutcome(
            raw=RawLLMResponse(
                content=content,
                model_id=model_id,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
                fallback_used=fallback_used,
                http_attempts=http_attempts,
            ),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )

    async def _execute_with_fallback(
        self,
        *,
        messages: Sequence[dict[str, str]],
        model_selection: ModelSelection,
        role_id: str,
        role_version: str,
        temperature: float,
        timeout_s: float,
        max_tokens: int,
        run_id: str | None,
        defer_success_ledger: bool,
    ) -> tuple[RawLLMResponse, bool, int]:
        primary_model = model_selection.primary
        alert_triggered = self._check_budget_guard(
            run_id=run_id,
            role_id=role_id,
            role_version=role_version,
            model_id=primary_model,
        )

        primary_outcome = await self._send_single_http_request(
            messages=messages,
            model_id=primary_model,
            role_id=role_id,
            temperature=temperature,
            timeout_s=timeout_s,
            max_tokens=max_tokens,
            fallback_used=False,
            http_attempts=1,
        )
        if primary_outcome.raw is not None:
            if not defer_success_ledger:
                self._record_ledger(
                    run_id=run_id,
                    role_id=role_id,
                    role_version=role_version,
                    model_id=primary_model,
                    tokens_in=primary_outcome.raw.tokens_in,
                    tokens_out=primary_outcome.raw.tokens_out,
                    cost_usd=primary_outcome.raw.cost_usd,
                    latency_ms=primary_outcome.raw.latency_ms,
                    status="SUCCEEDED",
                    error_code=None,
                )
            return primary_outcome.raw, alert_triggered, primary_outcome.raw.latency_ms

        if primary_outcome.error is None:
            raise OpenRouterError(
                "Missing error details for failed primary OpenRouter attempt.",
                error_code="INTERNAL_ERROR",
            )
        if not primary_outcome.retryable:
            self._record_ledger(
                run_id=run_id,
                role_id=role_id,
                role_version=role_version,
                model_id=primary_model,
                tokens_in=primary_outcome.tokens_in,
                tokens_out=primary_outcome.tokens_out,
                cost_usd=primary_outcome.cost_usd,
                latency_ms=primary_outcome.latency_ms,
                status="FAILED",
                error_code=primary_outcome.error.error_code,
            )
            raise _AttemptFailure(
                primary_outcome.error,
                model_id=primary_model,
                tokens_in=primary_outcome.tokens_in,
                tokens_out=primary_outcome.tokens_out,
                cost_usd=primary_outcome.cost_usd,
                total_latency_ms=primary_outcome.latency_ms,
                budget_alert_triggered=alert_triggered,
            )

        logger.warning(
            "Primary model %s failed with retryable error [%s] for role=%s; "
            "retrying once on fallback %s.",
            primary_model,
            primary_outcome.error.error_code,
            role_id,
            model_selection.fallback,
        )
        self._record_ledger(
            run_id=run_id,
            role_id=role_id,
            role_version=role_version,
            model_id=primary_model,
            tokens_in=primary_outcome.tokens_in,
            tokens_out=primary_outcome.tokens_out,
            cost_usd=primary_outcome.cost_usd,
            latency_ms=primary_outcome.latency_ms,
            status="RETRIED",
            error_code=primary_outcome.error.error_code,
        )

        fallback_model = model_selection.fallback
        fallback_alert = self._check_budget_guard(
            run_id=run_id,
            role_id=role_id,
            role_version=role_version,
            model_id=fallback_model,
        )
        alert_triggered = alert_triggered or fallback_alert

        fallback_outcome = await self._send_single_http_request(
            messages=messages,
            model_id=fallback_model,
            role_id=role_id,
            temperature=temperature,
            timeout_s=timeout_s,
            max_tokens=max_tokens,
            fallback_used=True,
            http_attempts=2,
        )

        combined_latency_ms = primary_outcome.latency_ms + fallback_outcome.latency_ms
        if fallback_outcome.raw is not None:
            if not defer_success_ledger:
                self._record_ledger(
                    run_id=run_id,
                    role_id=role_id,
                    role_version=role_version,
                    model_id=fallback_model,
                    tokens_in=fallback_outcome.raw.tokens_in,
                    tokens_out=fallback_outcome.raw.tokens_out,
                    cost_usd=fallback_outcome.raw.cost_usd,
                    latency_ms=fallback_outcome.raw.latency_ms,
                    status="SUCCEEDED",
                    error_code=None,
                )
            return fallback_outcome.raw, alert_triggered, combined_latency_ms

        if fallback_outcome.error is None:
            raise OpenRouterError(
                "Missing error details for failed fallback OpenRouter attempt.",
                error_code="INTERNAL_ERROR",
            )
        self._record_ledger(
            run_id=run_id,
            role_id=role_id,
            role_version=role_version,
            model_id=fallback_model,
            tokens_in=fallback_outcome.tokens_in,
            tokens_out=fallback_outcome.tokens_out,
            cost_usd=fallback_outcome.cost_usd,
            latency_ms=fallback_outcome.latency_ms,
            status="FAILED",
            error_code=fallback_outcome.error.error_code,
        )
        raise _AttemptFailure(
            fallback_outcome.error,
            model_id=fallback_model,
            tokens_in=primary_outcome.tokens_in + fallback_outcome.tokens_in,
            tokens_out=primary_outcome.tokens_out + fallback_outcome.tokens_out,
            cost_usd=float(
                Decimal(str(primary_outcome.cost_usd))
                + Decimal(str(fallback_outcome.cost_usd))
            ),
            total_latency_ms=combined_latency_ms,
            budget_alert_triggered=alert_triggered,
        )

    async def chat_completion(
        self,
        messages: Sequence[dict[str, str]],
        *,
        model_selection: ModelSelection | None = None,
        preset_name: str = "economy",
        stage: StageType = "advocate",
        role_id: str = "system",
        role_version: str = "v1.0",
        temperature: float | None = None,
        timeout_s: float | None = None,
        max_tokens: int | None = None,
        run_id: str | None = None,
    ) -> RawLLMResponse:
        """Execute a low-level OpenRouter chat completion with budget guard and fallback."""
        resolved_selection = (
            model_selection
            if model_selection is not None
            else resolve_model_selection(self.models_config, preset_name, stage, role_id)
        )
        if temperature is not None:
            resolved_temperature = temperature
        elif stage == "advocate":
            resolved_temperature = self.advocate_temperature
        elif stage == "judge":
            resolved_temperature = self.judge_temperature
        else:
            resolved_temperature = 0.0

        if timeout_s is not None:
            resolved_timeout_s = timeout_s
        elif stage == "advocate":
            resolved_timeout_s = self.advocate_timeout_s
        elif stage == "judge":
            resolved_timeout_s = self.judge_timeout_s
        else:
            resolved_timeout_s = self.gate_b_timeout_s

        resolved_max_tokens = max_tokens if max_tokens is not None else self.max_tokens

        try:
            raw, _, _ = await self._execute_with_fallback(
                messages=messages,
                model_selection=resolved_selection,
                role_id=role_id,
                role_version=role_version,
                temperature=resolved_temperature,
                timeout_s=resolved_timeout_s,
                max_tokens=resolved_max_tokens,
                run_id=run_id,
                defer_success_ledger=False,
            )
            return raw
        except _AttemptFailure as failure:
            raise failure.cause from failure

    async def _call_validated_agent(
        self,
        *,
        base_messages: list[dict[str, str]],
        stage: Literal["advocate", "judge"],
        role_id: str,
        role_version: str,
        preset_name: str,
        temperature: float,
        timeout_s: float,
        run_id: str | None,
        max_retries: int,
        parse_and_validate: Callable[[str], tuple[TModel | None, GateAResult]],
    ) -> AgentCallResult[TModel]:
        if max_retries < 0:
            raise OpenRouterConfigError(
                f"max_retries must be >= 0 (got {max_retries}).",
                error_code="INVALID_RETRY_CONFIG",
            )

        model_selection = resolve_model_selection(
            self.models_config, preset_name, stage, role_id
        )
        total_tokens_in = 0
        total_tokens_out = 0
        total_cost_dec = Decimal("0")
        total_latency_ms = 0
        any_budget_alert = False
        current_messages: list[dict[str, str]] = list(base_messages)
        total_attempts = max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                raw, attempt_alert, attempt_latency_ms = await self._execute_with_fallback(
                    messages=current_messages,
                    model_selection=model_selection,
                    role_id=role_id,
                    role_version=role_version,
                    temperature=temperature,
                    timeout_s=timeout_s,
                    max_tokens=self.max_tokens,
                    run_id=run_id,
                    defer_success_ledger=True,
                )
            except BudgetExceededError:
                raise
            except _AttemptFailure as failure:
                total_tokens_in += failure.tokens_in
                total_tokens_out += failure.tokens_out
                total_cost_dec += Decimal(str(failure.cost_usd))
                total_latency_ms += failure.total_latency_ms
                any_budget_alert = any_budget_alert or failure.budget_alert_triggered
                return AgentCallResult(
                    status="FAILED",
                    role_id=role_id,
                    role_version=role_version,
                    model_id=failure.model_id,
                    attempt_count=attempt,
                    parsed_output=None,
                    gate_a_result=None,
                    raw_response_text=None,
                    total_tokens_in=total_tokens_in,
                    total_tokens_out=total_tokens_out,
                    total_cost_usd=float(total_cost_dec),
                    total_latency_ms=total_latency_ms,
                    error_code=failure.cause.error_code,
                    error_message=str(failure.cause),
                    budget_alert_triggered=any_budget_alert,
                )

            any_budget_alert = any_budget_alert or attempt_alert
            total_tokens_in += raw.tokens_in
            total_tokens_out += raw.tokens_out
            total_cost_dec += Decimal(str(raw.cost_usd))
            total_latency_ms += attempt_latency_ms

            parsed, gate_a_result = parse_and_validate(raw.content)
            if gate_a_result.passed and parsed is not None:
                self._record_ledger(
                    run_id=run_id,
                    role_id=role_id,
                    role_version=role_version,
                    model_id=raw.model_id,
                    tokens_in=raw.tokens_in,
                    tokens_out=raw.tokens_out,
                    cost_usd=raw.cost_usd,
                    latency_ms=raw.latency_ms,
                    status="SUCCEEDED",
                    error_code=None,
                )
                return AgentCallResult(
                    status="PASSED",
                    role_id=role_id,
                    role_version=role_version,
                    model_id=raw.model_id,
                    attempt_count=attempt,
                    parsed_output=parsed,
                    gate_a_result=gate_a_result,
                    raw_response_text=raw.content,
                    total_tokens_in=total_tokens_in,
                    total_tokens_out=total_tokens_out,
                    total_cost_usd=float(total_cost_dec),
                    total_latency_ms=total_latency_ms,
                    error_code=None,
                    error_message=None,
                    budget_alert_triggered=any_budget_alert,
                )

            primary_error_code = (
                gate_a_result.violations[0].code
                if gate_a_result.violations
                else "GATE_A_VALIDATION_FAILED"
            )
            error_message = (
                "; ".join(
                    f"[{v.code}] {v.field}: {v.message}" for v in gate_a_result.violations
                )
                if gate_a_result.violations
                else "Gate A validation failed."
            )

            if attempt <= max_retries:
                logger.warning(
                    "Gate A validation failed for role=%s attempt=%d/%d [%s]; retrying.",
                    role_id,
                    attempt,
                    total_attempts,
                    primary_error_code,
                )
                self._record_ledger(
                    run_id=run_id,
                    role_id=role_id,
                    role_version=role_version,
                    model_id=raw.model_id,
                    tokens_in=raw.tokens_in,
                    tokens_out=raw.tokens_out,
                    cost_usd=raw.cost_usd,
                    latency_ms=raw.latency_ms,
                    status="RETRIED",
                    error_code=primary_error_code,
                )
                current_messages = _build_gate_a_retry_messages(
                    base_messages, gate_a_result.violations
                )
                continue

            self._record_ledger(
                run_id=run_id,
                role_id=role_id,
                role_version=role_version,
                model_id=raw.model_id,
                tokens_in=raw.tokens_in,
                tokens_out=raw.tokens_out,
                cost_usd=raw.cost_usd,
                latency_ms=raw.latency_ms,
                status="FAILED",
                error_code=primary_error_code,
            )
            return AgentCallResult(
                status="FAILED",
                role_id=role_id,
                role_version=role_version,
                model_id=raw.model_id,
                attempt_count=attempt,
                parsed_output=None,
                gate_a_result=gate_a_result,
                raw_response_text=raw.content,
                total_tokens_in=total_tokens_in,
                total_tokens_out=total_tokens_out,
                total_cost_usd=float(total_cost_dec),
                total_latency_ms=total_latency_ms,
                error_code=primary_error_code,
                error_message=error_message,
                budget_alert_triggered=any_budget_alert,
            )

        raise OpenRouterError(
            "Exhausted validated agent attempts unexpectedly.",
            error_code="INTERNAL_ERROR",
        )

    async def call_advocate(
        self,
        charge_sheet: ChargeSheet,
        role: AdvocateRole,
        *,
        preset_name: str = "economy",
        run_id: str | None = None,
        max_retries: int = 2,
    ) -> AgentCallResult[AdvocateBrief]:
        """Run one isolated Advocate call with Gate A validation and bounded retries."""
        base_messages = build_advocate_messages(charge_sheet, role)
        return await self._call_validated_agent(
            base_messages=base_messages,
            stage="advocate",
            role_id=role.role_id,
            role_version=role.version,
            preset_name=preset_name,
            temperature=self.advocate_temperature,
            timeout_s=self.advocate_timeout_s,
            run_id=run_id,
            max_retries=max_retries,
            parse_and_validate=lambda text: parse_and_validate_advocate(
                text, charge_sheet, role
            ),
        )

    async def call_judge(
        self,
        charge_sheet: ChargeSheet,
        advocate_briefs: Mapping[str, AdvocateBrief],
        role: JudgeRole,
        *,
        preset_name: str = "economy",
        brief_order: Sequence[str] | None = None,
        run_id: str | None = None,
        max_retries: int = 2,
    ) -> AgentCallResult[JudgeRuling]:
        """Run one isolated Judge call with Gate A validation and bounded retries."""
        base_messages = build_judge_messages(
            charge_sheet, advocate_briefs, role, brief_order=brief_order
        )
        return await self._call_validated_agent(
            base_messages=base_messages,
            stage="judge",
            role_id=role.role_id,
            role_version=role.version,
            preset_name=preset_name,
            temperature=self.judge_temperature,
            timeout_s=self.judge_timeout_s,
            run_id=run_id,
            max_retries=max_retries,
            parse_and_validate=lambda text: parse_and_validate_judge(
                text, charge_sheet, role
            ),
        )
