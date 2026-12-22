"""FastAPI application factory with clean lifespan resource management."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.api.body_limit import RequestBodyLimitMiddleware
from src.api.rate_limit import SlidingWindowRateLimiter
from src.api.routes import STATIC_DIR, router
from src.core.assets import AssetBundle, load_asset_bundle
from src.core.logging import configure_logging
from src.core.openrouter import OpenRouterClient
from src.core.orchestrator import RunEventBus, TribunalOrchestrator
from src.db.session import create_db_engine, create_session_factory, get_database_url, init_db

MAX_RETRIES_PER_IP_PER_HOUR = 20


def resolve_trusted_proxy_hops() -> int:
    """Read ``TRUSTED_PROXY_HOPS``, treating legacy ``TRUST_PROXY_HEADERS=true`` as 1."""
    raw_hops = os.environ.get("TRUSTED_PROXY_HOPS", "").strip()
    if raw_hops:
        if not raw_hops.isdecimal():
            raise ValueError(f"TRUSTED_PROXY_HOPS must be an integer >= 0; got {raw_hops!r}.")
        return int(raw_hops)
    legacy = os.environ.get("TRUST_PROXY_HEADERS", "").strip().lower()
    return 1 if legacy in {"1", "true", "yes"} else 0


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
) -> FastAPI:
    """Create a FastAPI app without performing DB, file, or env side effects at import time."""

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        owned_engine: Engine | None = None
        owned_client: OpenRouterClient | None = None
        orchestrator: TribunalOrchestrator | None = None

        try:
            # Load .env before anything below reads the environment.
            if session_factory is None or openrouter_client is None or trusted_proxy_hops is None:
                load_dotenv(override=False)
            resolved_proxy_hops = (
                trusted_proxy_hops
                if trusted_proxy_hops is not None
                else resolve_trusted_proxy_hops()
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
            yield
        finally:
            if orchestrator is not None:
                await orchestrator.shutdown()
            if owned_client is not None:
                await owned_client.aclose()
            if owned_engine is not None:
                owned_engine.dispose()

    fastapi_app = FastAPI(
        title="The Tribunal",
        version="0.1.0",
        description="Structured multi-agent moral and political inquiry API.",
        lifespan=lifespan,
    )
    fastapi_app.add_middleware(RequestBodyLimitMiddleware)
    fastapi_app.include_router(router)
    fastapi_app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return fastapi_app


app = create_app()
