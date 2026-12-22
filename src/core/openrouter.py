"""Async model client for OpenRouter and NVIDIA NIM.

Every call passes the budget guard, may use one fallback model, and writes one ledger row.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import os
import random
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import count
from typing import Any, Generic, Literal, TypeVar
from urllib.parse import urlsplit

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
from src.core.gate_b import (
    AUDITOR_REPLY_MODEL,
    GATE_B_VERSION,
    GateBResult,
    build_gate_b_advocate_messages,
    build_gate_b_judge_messages,
    gate_b_failure,
    gate_b_ledger_role_id,
    parse_gate_b_reply,
)
from src.core.logging import get_logger, redact_secrets
from src.core.schemas import (
    AdvocateBrief,
    AdvocateRole,
    ChargeSheet,
    JudgeRole,
    JudgeRuling,
    ModelPreset,
    ModelsConfig,
    ModelSelection,
    ProviderName,
    ReasoningEffort,
)
from src.core.text_safety import sanitize_text_for_db
from src.db.repository import SpendSummary, get_spend_summary, record_ledger_entry
from src.db.session import session_scope

logger = get_logger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)
TResult = TypeVar("TResult")
StageType = Literal["advocate", "judge", "gate_b_auditor"]

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 502, 503, 504})
DEFAULT_OPENROUTER_COMPLETIONS_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
# NVIDIA documents ``temperature`` for Nemotron Lightning as strictly above 0.
NVIDIA_MIN_TEMPERATURE = 0.01
API_KEY_ENV_VARS: dict[ProviderName, str] = {
    "openrouter": "OPENROUTER_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
}
_PROVIDER_LABELS: dict[ProviderName, str] = {"openrouter": "OpenRouter", "nvidia": "NVIDIA NIM"}
_ERROR_CODE_PREFIXES: dict[ProviderName, str] = {"openrouter": "OPENROUTER", "nvidia": "NVIDIA"}
DEFAULT_ADVOCATE_MAX_TOKENS = 4096
DEFAULT_JUDGE_MAX_TOKENS = 8192
DEFAULT_GATE_B_MAX_TOKENS = 4096
DEFAULT_PAID_CALL_RESERVATION_USD = 0.02
# Audits use a cheap model, so a full-size reservation would block most of a parallel round.
DEFAULT_GATE_B_CALL_RESERVATION_USD = 0.005
FREE_ROUTER_MODEL_ID = "openrouter/free"
MAX_MODEL_ID_LENGTH = 128
MAX_ERROR_DETAIL_CHARS = 300
# HTTP 429 on the primary model: bounded waits before switching to the fallback.
MAX_PRIMARY_RATE_LIMIT_RETRIES = 2
# HTTP 200 with no content from the primary model: ask it again before failing.
MAX_PRIMARY_EMPTY_REPLY_RETRIES = 1
RETRY_AFTER_MIN_S = 0.5
RETRY_AFTER_MAX_S = 8.0
RATE_LIMIT_BACKOFF_BASE_S = 2.0
RATE_LIMIT_JITTER_MAX_S = 0.75
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
# Flat rates used only when a paid model omits usage.cost. Some configured models charge
# more than this, so the estimate can be too low for them.
_FALLBACK_INPUT_USD_PER_TOKEN = Decimal("1.00") / Decimal(1_000_000)
_FALLBACK_OUTPUT_USD_PER_TOKEN = Decimal("3.00") / Decimal(1_000_000)
_FALLBACK_MIN_COST_USD = Decimal("0.0001")
StatusCallback = Callable[[str, int], Awaitable[None] | None]
SleepFn = Callable[[float], Awaitable[None]]
LedgerStatus = Literal["SUCCEEDED", "RETRIED", "FAILED", "CANCELLED", "BUDGET_BLOCKED"]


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


class CallLimitReachedError(OpenRouterError):
    """Raised before dispatch once ``max_http_calls`` requests have been sent."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            f"The limit of {limit} HTTP calls for this client is used up; no request was sent.",
            error_code="CALL_LIMIT_REACHED",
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
    """Result of one outbound HTTP request before retry/fallback or Gate A handling.

    ``model_id`` is the model named in the response payload, or the requested model when
    no payload named one.
    """

    model_id: str
    raw: RawLLMResponse | None = None
    error: OpenRouterTransportError | OpenRouterResponseError | None = None
    retryable: bool = False
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    retry_after_s: float | None = None


@dataclass(frozen=True)
class _Reservation:
    """Estimated cost held against budget caps while one HTTP call is in flight."""

    run_id: str | None
    amount_usd: Decimal


@dataclass
class _CallTicket:
    """One dispatched HTTP call, tracked until its single ledger row is settled."""

    reservation_id: int
    run_id: str | None
    role_id: str
    role_version: str
    model_id: str
    started_at: float = field(default_factory=time.perf_counter)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int | None = None
    settled: bool = False

    def apply(self, outcome: _SingleHttpOutcome) -> None:
        """Copy billing facts from a completed HTTP exchange."""
        self.model_id = outcome.model_id
        self.tokens_in = outcome.tokens_in
        self.tokens_out = outcome.tokens_out
        self.cost_usd = outcome.cost_usd
        self.latency_ms = outcome.latency_ms


def is_free_model(model_id: str) -> bool:
    """Return True for OpenRouter zero-cost slugs (``*:free`` and ``openrouter/free``)."""
    return model_id.endswith(":free") or model_id == FREE_ROUTER_MODEL_ID


@dataclass(frozen=True)
class _ModelTarget:
    """One model with its provider and only the reasoning options set for that model."""

    model_id: str
    provider: ProviderName
    reasoning_effort: ReasoningEffort | None = None
    reasoning_budget: int | None = None
    chat_template_kwargs: Mapping[str, bool | int | str] | None = None

    @property
    def is_free(self) -> bool:
        """Return True when calls cost nothing. NVIDIA's hosted trial API is not billed."""
        return self.provider == "nvidia" or is_free_model(self.model_id)


def _primary_target(selection: ModelSelection) -> _ModelTarget:
    return _ModelTarget(
        model_id=selection.primary,
        provider=selection.provider,
        reasoning_effort=selection.reasoning_effort,
        reasoning_budget=selection.reasoning_budget,
        chat_template_kwargs=selection.chat_template_kwargs,
    )


def _fallback_target(selection: ModelSelection) -> _ModelTarget:
    """Describe the fallback without leaking options its model may not support."""
    provider = selection.resolved_fallback_provider
    effort = selection.fallback_reasoning_effort
    if effort is None and provider == selection.provider == "openrouter":
        effort = selection.reasoning_effort
    return _ModelTarget(
        model_id=selection.fallback,
        provider=provider,
        reasoning_effort=effort,
        reasoning_budget=selection.fallback_reasoning_budget,
    )


def _preset_targets(preset: ModelPreset) -> list[_ModelTarget]:
    selections = (
        preset.advocate,
        preset.judge,
        preset.gate_b_auditor,
        *preset.role_overrides.values(),
    )
    return [build(s) for s in selections for build in (_primary_target, _fallback_target)]


def preset_providers(preset: ModelPreset) -> list[ProviderName]:
    """Return every provider the preset can call, fallbacks included, in a stable order."""
    used = {target.provider for target in _preset_targets(preset)}
    return [provider for provider in API_KEY_ENV_VARS if provider in used]


def is_paid_preset(preset: ModelPreset) -> bool:
    """Return True if any primary or fallback model in the preset is billed."""
    return any(not target.is_free for target in _preset_targets(preset))


def _elapsed_ms(started_at: float) -> int:
    return max(0, int(round((time.perf_counter() - started_at) * 1000)))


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


def _resolve_completions_endpoint(
    raw_url: str,
    *,
    env_name: str = "OPENROUTER_BASE_URL",
    default_url: str = DEFAULT_OPENROUTER_COMPLETIONS_URL,
) -> str:
    """Validate and normalize a base or completions URL to ``.../chat/completions``.

    Every request carries the API key, so plain HTTP is accepted only for loopback hosts.
    Errors never echo the URL because it may embed credentials.
    """

    def _reject(reason: str) -> OpenRouterConfigError:
        return OpenRouterConfigError(
            f"Invalid {env_name}: {reason}", error_code="INVALID_BASE_URL"
        )

    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        return default_url

    try:
        parsed = urlsplit(cleaned)
        host = parsed.hostname
        _ = parsed.port  # Property access validates the port.
    except ValueError as exc:
        raise _reject("the URL could not be parsed.") from exc

    if parsed.scheme not in {"http", "https"} or not host:
        raise _reject("expected an https URL with a non-empty host.")
    if parsed.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise _reject("plain http is allowed only for loopback hosts; use https.")
    if parsed.username is not None or parsed.password is not None:
        raise _reject("embedded credentials are not allowed.")
    if "?" in cleaned or "#" in cleaned:
        raise _reject("query strings and fragments are not allowed.")

    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


async def _emit_status(
    callback: StatusCallback | None,
    status: str,
    attempt: int,
) -> None:
    if callback is None:
        return
    try:
        result = callback(status, attempt)
        if inspect.isawaitable(result):
            await result
    except Exception:
        # Progress reporting is best effort: it must never abort a billed call.
        logger.exception("Status callback failed for status=%s attempt=%d.", status, attempt)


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


def _estimate_missing_cost(model_id: str, tokens_in: int, tokens_out: int) -> float:
    """Price a call at flat rates when its provider reported no usable ``usage.cost``."""
    if is_free_model(model_id) or tokens_in + tokens_out <= 0:
        return 0.0
    estimate = (
        tokens_in * _FALLBACK_INPUT_USD_PER_TOKEN + tokens_out * _FALLBACK_OUTPUT_USD_PER_TOKEN
    )
    return float(max(estimate, _FALLBACK_MIN_COST_USD))


def _parse_reported_cost(raw_cost: Any) -> float | None:
    if raw_cost is None or isinstance(raw_cost, bool):
        return None
    try:
        cost_usd = float(raw_cost)
    except (TypeError, ValueError, OverflowError):
        return None
    return cost_usd if math.isfinite(cost_usd) and cost_usd >= 0.0 else None


def _extract_usage(
    payload: Mapping[str, Any],
    *,
    role_id: str,
    target: _ModelTarget,
) -> tuple[int, int, float]:
    """Return token counts and cost, estimating the cost when a paid call omits it.

    NVIDIA calls always cost $0, and its replies carry no ``usage.cost``.

    Free or paid status follows the *requested* slug, because that is what is billed and
    providers may drop the ``:free`` suffix from the model they echo back.
    """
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

    if target.provider == "nvidia":
        return tokens_in, tokens_out, 0.0

    requested_model_id = target.model_id
    raw_cost = usage.get("cost")
    reported_cost = _parse_reported_cost(raw_cost)
    if reported_cost is not None:
        return tokens_in, tokens_out, reported_cost

    cost_usd = _estimate_missing_cost(requested_model_id, tokens_in, tokens_out)
    logger.warning(
        "OpenRouter response had missing or invalid usage.cost=%r for role=%s model=%s; "
        "recording cost_usd=%.6f.",
        raw_cost,
        role_id,
        requested_model_id,
        cost_usd,
    )
    return tokens_in, tokens_out, cost_usd


def _sanitize_error_detail(text: str) -> str:
    """Redact secrets first, then flatten to one line and truncate.

    Truncating first could leave part of a key that no longer matches any pattern.
    """
    single_line = " ".join(sanitize_text_for_db(redact_secrets(text)).split())
    return single_line[:MAX_ERROR_DETAIL_CHARS]


def _extract_http_error_detail(response: httpx.Response) -> str:
    """Return OpenRouter's reason, including the upstream provider's when it is given."""
    try:
        payload = response.json()
    except (ValueError, RecursionError):
        return _sanitize_error_detail(response.text)

    if isinstance(payload, Mapping) and payload.get("error") is not None:
        err = payload["error"]
        if not isinstance(err, Mapping):
            return _sanitize_error_detail(str(err))
        detail = str(err.get("message") or err)
        metadata = err.get("metadata")
        upstream = metadata.get("raw") if isinstance(metadata, Mapping) else None
        if upstream:
            detail = f"{detail} (upstream: {upstream})"
        return _sanitize_error_detail(detail)
    return _sanitize_error_detail(json.dumps(payload, ensure_ascii=False))


def _parse_retry_after(response: httpx.Response) -> float | None:
    """Return a positive numeric ``Retry-After`` in seconds, or None when unusable."""
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _rate_limit_wait_s(retry_index: int, retry_after_s: float | None) -> float:
    """Seconds to wait before primary retry ``retry_index`` (0-based) after an HTTP 429."""
    base_s: float = (
        min(max(retry_after_s, RETRY_AFTER_MIN_S), RETRY_AFTER_MAX_S)
        if retry_after_s is not None
        else RATE_LIMIT_BACKOFF_BASE_S * 2**retry_index
    )
    # Jitter keeps parallel agents from retrying in lockstep. It is added after the clamp,
    # otherwise agents told to wait longer than the maximum would still move together.
    return base_s + random.uniform(0.0, RATE_LIMIT_JITTER_MAX_S)


def _build_response_format(
    provider: ProviderName, response_model: type[BaseModel] | None
) -> dict[str, Any]:
    """Ask for JSON, constrained to ``response_model`` where the provider takes a schema.

    This only makes a valid reply more likely. Gate A and the Gate B parser still decide.
    """
    if provider == "openrouter" or response_model is None:
        return {"type": "json_object"}
    return {
        "type": "json_schema",
        "json_schema": {
            "name": response_model.__name__.strip("_"),
            "schema": response_model.model_json_schema(),
        },
    }


def _extract_content_from_http_200(payload: Mapping[str, Any], label: str = "OpenRouter") -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise OpenRouterResponseError(
            f"{label} HTTP 200 payload missing non-empty 'choices' list.",
            error_code="MISSING_CHOICES",
        )
    first_choice = choices[0]
    if not isinstance(first_choice, Mapping):
        raise OpenRouterResponseError(
            f"{label} HTTP 200 payload has invalid choices[0] entry.",
            error_code="INVALID_CHOICES",
        )
    message = first_choice.get("message")
    if not isinstance(message, Mapping):
        raise OpenRouterResponseError(
            f"{label} HTTP 200 payload missing choices[0].message object.",
            error_code="MISSING_MESSAGE",
        )
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise OpenRouterResponseError(
            f"{label} HTTP 200 payload has empty choices[0].message.content.",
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
    # Violation fields may quote model-chosen keys, which must stay UTF-8 encodable.
    return [*base_messages, {"role": "user", "content": sanitize_text_for_db(feedback)}]


class OpenRouterClient:
    """Async HTTP client for every provider, enforcing budget guards, fallback, and the ledger."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        session: Session | None = None,
        models_config: ModelsConfig | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        nvidia_api_key: str | None = None,
        nvidia_base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        advocate_timeout_s: float = 45.0,
        judge_timeout_s: float = 60.0,
        gate_b_timeout_s: float = 30.0,
        max_tokens: int | None = None,
        advocate_max_tokens: int = DEFAULT_ADVOCATE_MAX_TOKENS,
        judge_max_tokens: int = DEFAULT_JUDGE_MAX_TOKENS,
        gate_b_max_tokens: int = DEFAULT_GATE_B_MAX_TOKENS,
        advocate_temperature: float = 0.3,
        judge_temperature: float = 0.1,
        paid_call_reservation_usd: float = DEFAULT_PAID_CALL_RESERVATION_USD,
        gate_b_call_reservation_usd: float = DEFAULT_GATE_B_CALL_RESERVATION_USD,
        max_http_calls: int | None = None,
        sleep_fn: SleepFn = asyncio.sleep,
    ) -> None:
        for name, amount in (
            ("paid_call_reservation_usd", paid_call_reservation_usd),
            ("gate_b_call_reservation_usd", gate_b_call_reservation_usd),
        ):
            if not math.isfinite(amount) or amount < 0:
                raise OpenRouterConfigError(
                    f"{name} must be a finite amount >= 0.",
                    error_code="INVALID_RESERVATION_CONFIG",
                )
        if max_http_calls is not None and max_http_calls < 1:
            raise OpenRouterConfigError(
                "max_http_calls must be >= 1.", error_code="INVALID_CALL_LIMIT"
            )
        self._session_factory = session_factory
        self._session = session
        self.models_config = (
            models_config if models_config is not None else load_models_config().data
        )
        raw_key = os.environ.get("OPENROUTER_API_KEY", "") if api_key is None else api_key
        self._api_key = raw_key.strip()
        if base_url is not None and base_url.strip():
            resolved_raw_url = base_url
        else:
            env_url = os.environ.get("OPENROUTER_BASE_URL", "")
            resolved_raw_url = env_url if env_url.strip() else DEFAULT_OPENROUTER_COMPLETIONS_URL
        self.completions_url = _resolve_completions_endpoint(resolved_raw_url)
        self.base_url = self.completions_url.removesuffix("/chat/completions")
        raw_nvidia_key = (
            os.environ.get(API_KEY_ENV_VARS["nvidia"], "")
            if nvidia_api_key is None
            else nvidia_api_key
        )
        self._nvidia_api_key = raw_nvidia_key.strip()
        self.nvidia_completions_url = _resolve_completions_endpoint(
            os.environ.get("NVIDIA_BASE_URL", "") if nvidia_base_url is None else nvidia_base_url,
            env_name="NVIDIA_BASE_URL",
            default_url=f"{DEFAULT_NVIDIA_BASE_URL}/chat/completions",
        )
        self._transport = transport
        self.advocate_timeout_s = advocate_timeout_s
        self.judge_timeout_s = judge_timeout_s
        self.gate_b_timeout_s = gate_b_timeout_s
        self.max_tokens = max_tokens
        self.advocate_max_tokens = advocate_max_tokens
        self.judge_max_tokens = judge_max_tokens
        self.gate_b_max_tokens = gate_b_max_tokens
        self.advocate_temperature = advocate_temperature
        self.judge_temperature = judge_temperature
        self.paid_call_reservation_usd = paid_call_reservation_usd
        self.gate_b_call_reservation_usd = gate_b_call_reservation_usd
        self.max_http_calls = max_http_calls
        self.http_calls_dispatched = 0
        self.http_calls_refused = 0
        self._sleep = sleep_fn
        self._budget_lock = asyncio.Lock()
        self._reservations: dict[int, _Reservation] = {}
        self._reservation_ids = count(1)

    async def aclose(self) -> None:
        """Idempotent async shutdown hook for lifecycle symmetry.

        Outbound requests use scoped ``async with httpx.AsyncClient(...)`` contexts,
        so no persistent client socket is held open across calls.
        """
        return None

    def is_provider_configured(self, provider: ProviderName) -> bool:
        """Return True if calls to ``provider`` can be sent.

        An injected transport stands in for OpenRouter credentials. NVIDIA always needs a key.
        """
        if provider == "nvidia":
            return bool(self._nvidia_api_key)
        return bool(self._api_key) or self._transport is not None

    def _require_credentials(self, selection: ModelSelection) -> None:
        """Fail before any request, even when only the fallback's provider lacks a key."""
        for provider in (selection.provider, selection.resolved_fallback_provider):
            if not self.is_provider_configured(provider):
                raise OpenRouterConfigError(
                    f"{API_KEY_ENV_VARS[provider]} is missing or empty.",
                    error_code=(
                        "MISSING_NVIDIA_API_KEY" if provider == "nvidia" else "MISSING_API_KEY"
                    ),
                )

    def _resolve_max_tokens(self, stage: StageType) -> int:
        if self.max_tokens is not None:
            return self.max_tokens
        if stage == "advocate":
            return self.advocate_max_tokens
        if stage == "judge":
            return self.judge_max_tokens
        return self.gate_b_max_tokens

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

    def _find_exceeded_caps(
        self,
        summary: SpendSummary,
        *,
        run_id: str | None,
        amount_usd: Decimal,
    ) -> tuple[str, ...]:
        """Return caps that recorded spend, in-flight calls, and this call would break."""
        reserved_total = sum((r.amount_usd for r in self._reservations.values()), Decimal(0))
        reserved_run = sum(
            (r.amount_usd for r in self._reservations.values() if r.run_id == run_id),
            Decimal(0),
        )
        checks = [
            (
                "daily",
                summary.daily_spend_usd,
                reserved_total,
                summary.daily_system_cap_usd,
            ),
            (
                "lifetime",
                summary.lifetime_spend_usd,
                reserved_total,
                summary.lifetime_system_cap_usd,
            ),
        ]
        if run_id is not None:
            checks.insert(
                0, ("run", summary.run_spend_usd, reserved_run, summary.max_run_cost_usd)
            )
        return tuple(
            name
            for name, spend, reserved, cap in checks
            if name in summary.exceeded_caps
            or Decimal(str(spend)) + reserved + amount_usd > Decimal(str(cap))
        )

    async def _reserve_call_budget(
        self,
        *,
        run_id: str | None,
        role_id: str,
        role_version: str,
        target: _ModelTarget,
        reservation_usd: float,
    ) -> tuple[_CallTicket, bool]:
        """Atomically check every cap and hold this call's estimated cost until settled."""
        model_id = target.model_id
        amount_usd = Decimal(0) if target.is_free else Decimal(str(reservation_usd))

        def _inspect(db_session: Session) -> tuple[SpendSummary, tuple[str, ...]]:
            summary = get_spend_summary(
                db_session, self.models_config.budget, run_id=run_id
            )
            exceeded = self._find_exceeded_caps(summary, run_id=run_id, amount_usd=amount_usd)
            if exceeded:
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
            return summary, exceeded

        async with self._budget_lock:
            if (
                self.max_http_calls is not None
                and self.http_calls_dispatched >= self.max_http_calls
            ):
                self.http_calls_refused += 1
                raise CallLimitReachedError(self.max_http_calls)
            summary, exceeded_caps = self._with_db_session(_inspect)
            if not exceeded_caps:
                self.http_calls_dispatched += 1
                reservation_id = next(self._reservation_ids)
                self._reservations[reservation_id] = _Reservation(run_id, amount_usd)

        if summary.alert_triggered:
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

        if exceeded_caps:
            raise BudgetExceededError(
                (
                    f"Budget cap exceeded for {list(exceeded_caps)} "
                    f"(run=${summary.run_spend_usd:.4f}/${summary.max_run_cost_usd:.4f}, "
                    f"daily=${summary.daily_spend_usd:.4f}/${summary.daily_system_cap_usd:.4f}, "
                    f"lifetime=${summary.lifetime_spend_usd:.4f}/"
                    f"${summary.lifetime_system_cap_usd:.4f}; "
                    f"this call reserves ${amount_usd:.4f} on top of other in-flight calls)."
                ),
                summary=summary,
                exceeded_caps=exceeded_caps,
            )
        ticket = _CallTicket(
            reservation_id=reservation_id,
            run_id=run_id,
            role_id=role_id,
            role_version=role_version,
            model_id=model_id,
        )
        return ticket, summary.alert_triggered

    def _settle_call(
        self,
        ticket: _CallTicket,
        status: LedgerStatus,
        error_code: str | None = None,
    ) -> None:
        """Write the single ledger row for a dispatched call, then release its reservation.

        Synchronous on purpose: nothing can cancel it between the write and the release.
        """
        if ticket.settled:
            return
        ticket.settled = True
        latency_ms = (
            ticket.latency_ms if ticket.latency_ms is not None else _elapsed_ms(ticket.started_at)
        )

        def _write(db_session: Session) -> None:
            record_ledger_entry(
                db_session,
                run_id=ticket.run_id,
                role_id=ticket.role_id,
                role_version=ticket.role_version,
                model_id=ticket.model_id,
                tokens_in=ticket.tokens_in,
                tokens_out=ticket.tokens_out,
                cost_usd=ticket.cost_usd,
                latency_ms=latency_ms,
                status=status,
                error_code=error_code,
            )

        try:
            try:
                self._with_db_session(_write)
            except Exception:
                logger.exception(
                    "Ledger write failed for role=%s model=%s; retrying once.",
                    ticket.role_id,
                    ticket.model_id,
                )
                self._with_db_session(_write)
        finally:
            self._reservations.pop(ticket.reservation_id, None)

    def _settle_interrupted_call(self, ticket: _CallTicket, exc: BaseException) -> None:
        """Settle a call aborted by ``exc`` without masking the original exception."""
        cancelled = isinstance(exc, asyncio.CancelledError)
        try:
            self._settle_call(
                ticket,
                "CANCELLED" if cancelled else "FAILED",
                "CANCELLED" if cancelled else "UNEXPECTED_ERROR",
            )
        except Exception:
            logger.exception(
                "Could not record ledger row for aborted call role=%s model=%s.",
                ticket.role_id,
                ticket.model_id,
            )

    def _build_http_request(
        self,
        *,
        messages: Sequence[dict[str, str]],
        target: _ModelTarget,
        temperature: float,
        max_tokens: int,
        response_model: type[BaseModel] | None,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        """Return the URL, headers, and JSON body in the shape ``target``'s provider accepts.

        NVIDIA's Nemotron schemas refuse unknown fields, so its body carries no
        OpenRouter-only ``usage`` or ``reasoning`` object.
        """
        body: dict[str, Any] = {
            "model": target.model_id,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": _build_response_format(target.provider, response_model),
        }
        if target.provider == "nvidia":
            body["temperature"] = max(temperature, NVIDIA_MIN_TEMPERATURE)
            if target.reasoning_effort is not None:
                body["reasoning_effort"] = target.reasoning_effort
            if target.reasoning_budget is not None:
                body["reasoning_budget"] = target.reasoning_budget
            if target.chat_template_kwargs is not None:
                body["chat_template_kwargs"] = dict(target.chat_template_kwargs)
            nvidia_headers = {
                "Authorization": f"Bearer {self._nvidia_api_key}",
                "Content-Type": "application/json",
            }
            return self.nvidia_completions_url, nvidia_headers, body

        body["usage"] = {"include": True}
        if target.reasoning_effort is not None:
            body["reasoning"] = {"effort": target.reasoning_effort}
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Title": "The Tribunal",
        }
        return self.completions_url, headers, body

    async def _send_single_http_request(
        self,
        *,
        messages: Sequence[dict[str, str]],
        target: _ModelTarget,
        role_id: str,
        temperature: float,
        timeout_s: float,
        max_tokens: int,
        fallback_used: bool,
        http_attempts: int,
        response_model: type[BaseModel] | None = None,
    ) -> _SingleHttpOutcome:
        model_id = target.model_id
        label = _PROVIDER_LABELS[target.provider]
        code_prefix = _ERROR_CODE_PREFIXES[target.provider]
        url, headers, request_body = self._build_http_request(
            messages=messages,
            target=target,
            temperature=temperature,
            max_tokens=max_tokens,
            response_model=response_model,
        )

        started_at = time.perf_counter()
        try:
            # httpx timeouts apply per read, so a slow drip could outlive them; the outer
            # deadline bounds connect, send, and the complete body read together.
            async with asyncio.timeout(timeout_s):
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(timeout_s),
                    transport=self._transport,
                ) as client:
                    response = await client.post(url, headers=headers, json=request_body)
        except (TimeoutError, httpx.TimeoutException) as exc:
            return _SingleHttpOutcome(
                model_id=model_id,
                error=OpenRouterTransportError(
                    f"{label} request timed out after {timeout_s}s "
                    f"for model {model_id}: {redact_secrets(str(exc))}",
                    error_code=f"{code_prefix}_TIMEOUT",
                ),
                retryable=True,
                latency_ms=_elapsed_ms(started_at),
            )
        except httpx.RequestError as exc:
            # TransportError plus non-transport failures such as DecodingError.
            return _SingleHttpOutcome(
                model_id=model_id,
                error=OpenRouterTransportError(
                    f"{label} transport error for model {model_id}: "
                    f"{redact_secrets(str(exc))}",
                    error_code=f"{code_prefix}_TRANSPORT_ERROR",
                ),
                retryable=isinstance(exc, httpx.TransportError),
                latency_ms=_elapsed_ms(started_at),
            )

        latency_ms = _elapsed_ms(started_at)
        if response.status_code != 200:
            detail = _extract_http_error_detail(response)
            detail_suffix = f": {detail}" if detail else ""
            retry_after_s: float | None = None
            if response.status_code == 429:
                retry_after_s = _parse_retry_after(response)
                logger.warning(
                    "%s HTTP 429 for role=%s model=%s; reason: %s",
                    label,
                    role_id,
                    model_id,
                    detail or "none given",
                )
            return _SingleHttpOutcome(
                model_id=model_id,
                error=OpenRouterTransportError(
                    f"{label} returned HTTP {response.status_code} "
                    f"for model {model_id}{detail_suffix}",
                    error_code=f"HTTP_{response.status_code}",
                    status_code=response.status_code,
                ),
                retryable=response.status_code in RETRYABLE_STATUS_CODES,
                latency_ms=latency_ms,
                retry_after_s=retry_after_s,
            )

        try:
            payload = response.json()
        except (ValueError, RecursionError) as exc:
            return _SingleHttpOutcome(
                model_id=model_id,
                error=OpenRouterResponseError(
                    f"{label} HTTP 200 body is not valid JSON for model {model_id}: "
                    f"{_sanitize_error_detail(str(exc))}",
                    error_code="INVALID_RESPONSE_JSON",
                ),
                latency_ms=latency_ms,
            )

        if not isinstance(payload, Mapping):
            return _SingleHttpOutcome(
                model_id=model_id,
                error=OpenRouterResponseError(
                    f"{label} HTTP 200 JSON root must be an object for model {model_id}.",
                    error_code="INVALID_RESPONSE_PAYLOAD",
                ),
                latency_ms=latency_ms,
            )

        raw_model = payload.get("model")
        returned_model = (
            sanitize_text_for_db(raw_model).strip()[:MAX_MODEL_ID_LENGTH]
            if isinstance(raw_model, str)
            else ""
        )
        actual_model_id = returned_model or model_id
        tokens_in, tokens_out, cost_usd = _extract_usage(
            payload, role_id=role_id, target=target
        )

        response_error: OpenRouterResponseError | None = None
        content = ""
        err_obj = payload.get("error")
        if err_obj is not None:
            err_msg = (
                str(err_obj.get("message") or err_obj)
                if isinstance(err_obj, Mapping)
                else str(err_obj)
            )
            response_error = OpenRouterResponseError(
                f"{label} API error payload for model {actual_model_id}: "
                f"{_sanitize_error_detail(err_msg)}",
                error_code=f"{code_prefix}_API_ERROR",
            )
        else:
            try:
                content = _extract_content_from_http_200(payload, label)
            except OpenRouterResponseError as exc:
                response_error = exc

        if response_error is not None:
            return _SingleHttpOutcome(
                model_id=actual_model_id,
                error=response_error,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
            )

        return _SingleHttpOutcome(
            model_id=actual_model_id,
            raw=RawLLMResponse(
                content=content,
                model_id=actual_model_id,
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
        reservation_usd: float | None = None,
        response_model: type[BaseModel] | None = None,
    ) -> tuple[RawLLMResponse, bool, list[_SingleHttpOutcome], _CallTicket]:
        """Call the primary model, then the fallback once on a retryable failure.

        An HTTP 429 on the primary is first retried on the primary, after a short wait, up
        to ``MAX_PRIMARY_RATE_LIMIT_RETRIES`` times. An empty HTTP 200 reply is retried on
        the primary ``MAX_PRIMARY_EMPTY_REPLY_RETRIES`` times and never moves to the fallback,
        because ``openrouter/free`` can pick another model on each call. Other retryable
        failures go straight to the fallback, which gets a single attempt.

        Failed calls are settled here, always before any wait, so no reservation or
        database session is held while sleeping. A successful call is returned with its unsettled
        ticket: the caller owns it and must settle it once validation finishes. The outcomes of
        all calls are returned too, because a retried empty reply is billed as well.
        """
        self._require_credentials(model_selection)
        primary = _primary_target(model_selection)
        fallback = _fallback_target(model_selection)

        async def _dispatch(
            target: _ModelTarget, *, is_fallback: bool, http_attempts: int
        ) -> tuple[_SingleHttpOutcome, _CallTicket, bool]:
            ticket, alert = await self._reserve_call_budget(
                run_id=run_id,
                role_id=role_id,
                role_version=role_version,
                target=target,
                reservation_usd=(
                    self.paid_call_reservation_usd if reservation_usd is None else reservation_usd
                ),
            )
            try:
                outcome = await self._send_single_http_request(
                    messages=messages,
                    target=target,
                    role_id=role_id,
                    temperature=temperature,
                    timeout_s=timeout_s,
                    max_tokens=max_tokens,
                    fallback_used=is_fallback,
                    http_attempts=http_attempts,
                    response_model=response_model,
                )
            except BaseException as exc:
                self._settle_interrupted_call(ticket, exc)
                raise
            ticket.apply(outcome)
            return outcome, ticket, alert

        outcomes: list[_SingleHttpOutcome] = []
        alert_triggered = False
        rate_limit_retries = 0
        empty_reply_retries = 0
        is_fallback = False
        while True:
            outcome, ticket, alert = await _dispatch(
                fallback if is_fallback else primary,
                is_fallback=is_fallback,
                http_attempts=len(outcomes) + 1,
            )
            outcomes.append(outcome)
            alert_triggered = alert_triggered or alert
            if outcome.raw is not None:
                return outcome.raw, alert_triggered, outcomes, ticket

            error = outcome.error or OpenRouterResponseError(
                "Missing error details for failed OpenRouter attempt.",
                error_code="INTERNAL_ERROR",
            )
            if (
                not is_fallback
                and error.error_code == "EMPTY_RESPONSE_CONTENT"
                and empty_reply_retries < MAX_PRIMARY_EMPTY_REPLY_RETRIES
            ):
                empty_reply_retries += 1
                self._settle_call(ticket, "RETRIED", error.error_code)
                logger.warning(
                    "Primary model %s returned an empty reply for role=%s (answered by %s); "
                    "retry %d/%d.",
                    model_selection.primary,
                    role_id,
                    outcome.model_id,
                    empty_reply_retries,
                    MAX_PRIMARY_EMPTY_REPLY_RETRIES,
                )
                continue
            if is_fallback or not outcome.retryable:
                self._settle_call(ticket, "FAILED", error.error_code)
                raise _AttemptFailure(
                    error,
                    model_id=outcome.model_id,
                    tokens_in=sum(o.tokens_in for o in outcomes),
                    tokens_out=sum(o.tokens_out for o in outcomes),
                    cost_usd=float(sum(Decimal(str(o.cost_usd)) for o in outcomes)),
                    total_latency_ms=sum(o.latency_ms for o in outcomes),
                    budget_alert_triggered=alert_triggered,
                )
            self._settle_call(ticket, "RETRIED", error.error_code)

            if (
                error.error_code == "HTTP_429"
                and rate_limit_retries < MAX_PRIMARY_RATE_LIMIT_RETRIES
            ):
                wait_s = _rate_limit_wait_s(rate_limit_retries, outcome.retry_after_s)
                rate_limit_retries += 1
                logger.warning(
                    "Primary model %s is rate limited for role=%s; waiting %.2fs before "
                    "retry %d/%d.",
                    model_selection.primary,
                    role_id,
                    wait_s,
                    rate_limit_retries,
                    MAX_PRIMARY_RATE_LIMIT_RETRIES,
                )
                await self._sleep(wait_s)
                continue

            logger.warning(
                "Primary model %s failed with retryable error [%s] for role=%s; "
                "retrying once on fallback %s.",
                model_selection.primary,
                error.error_code,
                role_id,
                model_selection.fallback,
            )
            is_fallback = True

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
        """Execute a low-level chat completion with budget guard and fallback."""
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
        elif resolved_selection.timeout_s is not None:
            resolved_timeout_s = resolved_selection.timeout_s
        elif stage == "advocate":
            resolved_timeout_s = self.advocate_timeout_s
        elif stage == "judge":
            resolved_timeout_s = self.judge_timeout_s
        else:
            resolved_timeout_s = self.gate_b_timeout_s

        resolved_max_tokens = (
            max_tokens if max_tokens is not None else self._resolve_max_tokens(stage)
        )

        try:
            raw, _, _, ticket = await self._execute_with_fallback(
                messages=messages,
                model_selection=resolved_selection,
                role_id=role_id,
                role_version=role_version,
                temperature=resolved_temperature,
                timeout_s=resolved_timeout_s,
                max_tokens=resolved_max_tokens,
                run_id=run_id,
            )
            self._settle_call(ticket, "SUCCEEDED")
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
        response_model: type[TModel],
        on_status: StatusCallback | None = None,
    ) -> AgentCallResult[TModel]:
        if max_retries < 0:
            raise OpenRouterConfigError(
                f"max_retries must be >= 0 (got {max_retries}).",
                error_code="INVALID_RETRY_CONFIG",
            )

        model_selection = resolve_model_selection(
            self.models_config, preset_name, stage, role_id
        )
        if model_selection.timeout_s is not None:
            timeout_s = model_selection.timeout_s
        resolved_max_tokens = self._resolve_max_tokens(stage)
        total_tokens_in = 0
        total_tokens_out = 0
        total_cost_dec = Decimal("0")
        total_latency_ms = 0
        any_budget_alert = False
        current_messages: list[dict[str, str]] = list(base_messages)
        total_attempts = max_retries + 1

        for attempt in range(1, total_attempts + 1):
            await _emit_status(on_status, "RUNNING", attempt)
            try:
                (
                    raw,
                    attempt_alert,
                    outcomes,
                    ticket,
                ) = await self._execute_with_fallback(
                    messages=current_messages,
                    model_selection=model_selection,
                    role_id=role_id,
                    role_version=role_version,
                    temperature=temperature,
                    timeout_s=timeout_s,
                    max_tokens=resolved_max_tokens,
                    run_id=run_id,
                    response_model=response_model,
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
            total_tokens_in += sum(o.tokens_in for o in outcomes)
            total_tokens_out += sum(o.tokens_out for o in outcomes)
            total_cost_dec += sum((Decimal(str(o.cost_usd)) for o in outcomes), Decimal(0))
            total_latency_ms += sum(o.latency_ms for o in outcomes)

            try:
                await _emit_status(on_status, "VALIDATING", attempt)
                parsed, gate_a_result = parse_and_validate(raw.content)
            except BaseException as exc:
                # The call is already billed, so its row must exist whatever happens here.
                self._settle_interrupted_call(ticket, exc)
                raise
            if gate_a_result.passed and parsed is not None:
                self._settle_call(ticket, "SUCCEEDED")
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
                self._settle_call(ticket, "RETRIED", primary_error_code)
                current_messages = _build_gate_a_retry_messages(
                    base_messages, gate_a_result.violations
                )
                await _emit_status(on_status, "RETRYING", attempt)
                continue

            self._settle_call(ticket, "FAILED", primary_error_code)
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
        on_status: StatusCallback | None = None,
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
            response_model=AdvocateBrief,
            on_status=on_status,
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
        on_status: StatusCallback | None = None,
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
            response_model=JudgeRuling,
            on_status=on_status,
        )

    async def audit_advocate(
        self,
        charge_sheet: ChargeSheet,
        role: AdvocateRole,
        brief: AdvocateBrief,
        *,
        preset_name: str,
        run_id: str | None = None,
    ) -> GateBResult:
        """Run the Gate B semantic audit on one Advocate's verified brief."""
        return await self._call_gate_b(
            messages=build_gate_b_advocate_messages(charge_sheet, role, brief),
            role_id=role.role_id,
            preset_name=preset_name,
            run_id=run_id,
        )

    async def audit_judge(
        self,
        charge_sheet: ChargeSheet,
        role: JudgeRole,
        ruling: JudgeRuling,
        *,
        preset_name: str,
        run_id: str | None = None,
    ) -> GateBResult:
        """Run the Gate B semantic audit on one Judge's verified ruling."""
        return await self._call_gate_b(
            messages=build_gate_b_judge_messages(charge_sheet, role, ruling),
            role_id=role.role_id,
            preset_name=preset_name,
            run_id=run_id,
        )

    async def _call_gate_b(
        self,
        *,
        messages: list[dict[str, str]],
        role_id: str,
        preset_name: str,
        run_id: str | None,
    ) -> GateBResult:
        """Audit once, returning every client error as a loud result instead of raising.

        The suffixed ledger ID also resolves the model, so an agent's ``role_overrides``
        entry can never make that agent's own model its auditor.
        """
        ledger_role_id = gate_b_ledger_role_id(role_id)
        selection = resolve_model_selection(
            self.models_config, preset_name, "gate_b_auditor", ledger_role_id
        )
        try:
            raw, _, _, ticket = await self._execute_with_fallback(
                messages=messages,
                model_selection=selection,
                role_id=ledger_role_id,
                role_version=GATE_B_VERSION,
                temperature=0.0,
                timeout_s=(
                    self.gate_b_timeout_s if selection.timeout_s is None else selection.timeout_s
                ),
                max_tokens=self._resolve_max_tokens("gate_b_auditor"),
                run_id=run_id,
                reservation_usd=self.gate_b_call_reservation_usd,
                response_model=AUDITOR_REPLY_MODEL,
            )
        except _AttemptFailure as failure:
            return gate_b_failure(failure.model_id, failure.cause.error_code, str(failure.cause))
        except OpenRouterError as exc:
            return gate_b_failure(selection.primary, exc.error_code, str(exc))

        try:
            result = parse_gate_b_reply(raw.content, raw.model_id)
        except BaseException as exc:
            # The call is already billed, so its row must exist whatever happens here.
            self._settle_interrupted_call(ticket, exc)
            raise
        self._settle_call(
            ticket, "SUCCEEDED" if result.error_code is None else "FAILED", result.error_code
        )
        return result
