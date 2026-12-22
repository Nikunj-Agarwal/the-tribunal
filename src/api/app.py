"""FastAPI application factory with clean lifespan resource management."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api.body_limit import RequestBodyLimitMiddleware
from src.api.rate_limit import SlidingWindowRateLimiter
from src.api.routes import STATIC_DIR, router
from src.core.assets import AssetBundle, load_asset_bundle
from src.core.logging import configure_logging, get_logger
from src.core.openrouter import OpenRouterClient
from src.core.orchestrator import RunEventBus, TribunalOrchestrator
from src.db.session import create_db_engine, create_session_factory, get_database_url, init_db

logger = get_logger(__name__)

MAX_RETRIES_PER_IP_PER_HOUR = 20
RECOVERY_SWEEP_SECONDS = 180.0
TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes"})
FALSY_ENV_VALUES = frozenset({"0", "false", "no"})

SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; "
        "form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


class SecurityHeadersMiddleware:
    """Add security headers to every response, and make browsers revalidate the UI files.

    Plain ASGI rather than ``BaseHTTPMiddleware``, so SSE streams pass through unwrapped.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path: str = scope["path"]
        is_ui_file = path == "/" or path.startswith("/static/")

        async def _send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS)
                if is_ui_file:
                    headers["Cache-Control"] = "no-cache"
            await send(message)

        await self._app(scope, receive, _send)


async def _internal_server_error(_request: Request, _exc: Exception) -> PlainTextResponse:
    """Match Starlette's default 500, which is sent outside all middleware, plus the headers."""
    return PlainTextResponse(
        "Internal Server Error", status_code=500, headers=SECURITY_HEADERS
    )


async def _sweep_interrupted_runs(orchestrator: TribunalOrchestrator) -> None:
    """Repeat recovery, since startup skips runs that were updated just before a crash."""
    while True:
        await asyncio.sleep(RECOVERY_SWEEP_SECONDS)
        try:
            orchestrator.recover_interrupted_runs()
        except SQLAlchemyError:
            logger.exception("Interrupted-run sweep failed; it will run again.")


def resolve_trusted_proxy_hops() -> int:
    """Read ``TRUSTED_PROXY_HOPS``, treating legacy ``TRUST_PROXY_HEADERS=true`` as 1."""
    raw_hops = os.environ.get("TRUSTED_PROXY_HOPS", "").strip()
    if raw_hops:
        if not raw_hops.isdecimal():
            raise ValueError(f"TRUSTED_PROXY_HOPS must be an integer >= 0; got {raw_hops!r}.")
        return int(raw_hops)
    legacy = os.environ.get("TRUST_PROXY_HEADERS", "").strip().lower()
    return 1 if legacy in TRUTHY_ENV_VALUES else 0


def resolve_allow_paid_presets() -> bool:
    """Read ``ALLOW_PAID_PRESETS`` (default true).

    A typo must not leave paid presets on, so an unknown value stops startup.
    """
    raw = os.environ.get("ALLOW_PAID_PRESETS", "").strip().lower()
    if not raw or raw in TRUTHY_ENV_VALUES:
        return True
    if raw in FALSY_ENV_VALUES:
        return False
    raise ValueError(f"ALLOW_PAID_PRESETS must be true or false; got {raw!r}.")


def openapi_docs_disabled() -> bool:
    """Read ``DISABLE_OPENAPI_DOCS``. The docs page loads a CDN, which the CSP blocks.

    Read when the app is created, before ``.env`` is loaded, so set it in the real environment.
    """
    return os.environ.get("DISABLE_OPENAPI_DOCS", "").strip().lower() in TRUTHY_ENV_VALUES


def create_app(
    *,
    session_factory: sessionmaker[Session] | None = None,
    openrouter_client: OpenRouterClient | None = None,
    asset_bundle: AssetBundle | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    retry_rate_limiter: SlidingWindowRateLimiter | None = None,
    heartbeat_seconds: float = 15.0,
    configure_app_logging: bool = True,
    trusted_proxy_hops: int | None = None,
    allow_paid_presets: bool | None = None,
) -> FastAPI:
    """Create a FastAPI app without performing DB, file, or env side effects at import time."""

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        owned_engine: Engine | None = None
        owned_client: OpenRouterClient | None = None
        orchestrator: TribunalOrchestrator | None = None
        sweep_task: asyncio.Task[None] | None = None

        try:
            # Load .env before anything below reads the environment.
            if session_factory is None or openrouter_client is None or trusted_proxy_hops is None:
                load_dotenv(override=False)
            resolved_proxy_hops = (
                trusted_proxy_hops
                if trusted_proxy_hops is not None
                else resolve_trusted_proxy_hops()
            )
            resolved_allow_paid = (
                allow_paid_presets
                if allow_paid_presets is not None
                else resolve_allow_paid_presets()
            )

            if configure_app_logging:
                configure_logging()

            resolved_bundle = (
                asset_bundle if asset_bundle is not None else load_asset_bundle()
            )
            resolved_session_factory = session_factory
            if resolved_session_factory is None:
                owned_engine = create_db_engine(get_database_url())
                init_db(owned_engine)
                resolved_session_factory = create_session_factory(owned_engine)

            resolved_client = openrouter_client
            if resolved_client is None:
                owned_client = OpenRouterClient(
                    session_factory=resolved_session_factory,
                    models_config=resolved_bundle.models_config.data,
                )
                resolved_client = owned_client

            event_bus = RunEventBus()
            orchestrator = TribunalOrchestrator(
                session_factory=resolved_session_factory,
                openrouter_client=resolved_client,
                asset_bundle=resolved_bundle,
                event_bus=event_bus,
            )
            orchestrator.recover_interrupted_runs()
            sweep_task = asyncio.create_task(_sweep_interrupted_runs(orchestrator))
            resolved_rate_limiter = (
                rate_limiter if rate_limiter is not None else SlidingWindowRateLimiter()
            )
            resolved_retry_limiter = (
                retry_rate_limiter
                if retry_rate_limiter is not None
                else SlidingWindowRateLimiter(max_requests=MAX_RETRIES_PER_IP_PER_HOUR)
            )

            fastapi_app.state.session_factory = resolved_session_factory
            fastapi_app.state.openrouter_client = resolved_client
            fastapi_app.state.asset_bundle = resolved_bundle
            fastapi_app.state.event_bus = event_bus
            fastapi_app.state.orchestrator = orchestrator
            fastapi_app.state.rate_limiter = resolved_rate_limiter
            fastapi_app.state.retry_rate_limiter = resolved_retry_limiter
            fastapi_app.state.heartbeat_seconds = heartbeat_seconds
            fastapi_app.state.trusted_proxy_hops = resolved_proxy_hops
            fastapi_app.state.allow_paid_presets = resolved_allow_paid
            yield
        finally:
            if sweep_task is not None:
                sweep_task.cancel()
                await asyncio.gather(sweep_task, return_exceptions=True)
            if orchestrator is not None:
                await orchestrator.shutdown()
            if owned_client is not None:
                await owned_client.aclose()
            if owned_engine is not None:
                owned_engine.dispose()

    docs_disabled = openapi_docs_disabled()
    fastapi_app = FastAPI(
        title="The Tribunal",
        version="0.1.0",
        description="Structured multi-agent moral and political inquiry API.",
        lifespan=lifespan,
        docs_url=None if docs_disabled else "/docs",
        redoc_url=None if docs_disabled else "/redoc",
        openapi_url=None if docs_disabled else "/openapi.json",
        exception_handlers={Exception: _internal_server_error},
    )
    fastapi_app.add_middleware(RequestBodyLimitMiddleware)
    # Added last, so it is outermost and also covers the body limit's own 413 responses.
    fastapi_app.add_middleware(SecurityHeadersMiddleware)
    fastapi_app.include_router(router)
    fastapi_app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return fastapi_app


app = create_app()
