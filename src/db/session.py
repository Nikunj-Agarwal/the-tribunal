"""Synchronous SQLAlchemy 2.0 engine, URL normalization, and session management."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.db.models import Base

DEFAULT_DATABASE_URL = "sqlite:///./data/tribunal.db"
POSTGRES_CONNECT_TIMEOUT_S = 10


def normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs to ``postgresql+psycopg://`` while preserving SQLite URLs."""
    cleaned = database_url.strip()
    if not cleaned:
        raise ValueError("Database URL must not be empty.")

    lowered = cleaned.lower()
    if lowered.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if lowered.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def get_database_url(database_url: str | None = None) -> str:
    """Resolve and normalize the database URL from argument, ``DATABASE_URL``, or default."""
    if database_url is not None:
        return normalize_database_url(database_url)
    env_url = os.environ.get("DATABASE_URL")
    raw_url = env_url if env_url is not None and env_url.strip() else DEFAULT_DATABASE_URL
    return normalize_database_url(raw_url)


def _is_memory_sqlite(normalized_url: str) -> bool:
    url = make_url(normalized_url)
    if url.get_backend_name() != "sqlite":
        return False
    database = url.database
    if not database or database == ":memory:":
        return True
    if url.query.get("mode") == "memory":
        return True
    return "mode=memory" in normalized_url.lower()


def ensure_sqlite_directory(normalized_url: str) -> None:
    """Ensure the parent directory exists for file-backed SQLite database URLs."""
    url = make_url(normalized_url)
    if url.get_backend_name() != "sqlite" or _is_memory_sqlite(normalized_url):
        return

    database = url.database
    if database is None:
        return
    if database.startswith("file:"):
        database = database[len("file:") :]
    if not database:
        return

    parent = Path(database).parent
    if str(parent) and str(parent) != ".":
        parent.mkdir(parents=True, exist_ok=True)


def _attach_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a configured synchronous SQLAlchemy 2.0 Engine for SQLite or PostgreSQL."""
    normalized_url = get_database_url(database_url)
    url = make_url(normalized_url)
    backend = url.get_backend_name()

    if backend == "sqlite":
        if _is_memory_sqlite(normalized_url):
            return create_engine(
                normalized_url,
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
                hide_parameters=True,
            )

        ensure_sqlite_directory(normalized_url)
        engine = create_engine(
            normalized_url,
            connect_args={"check_same_thread": False, "timeout": 30},
            hide_parameters=True,
        )
        _attach_sqlite_pragmas(engine)
        return engine

    # Pre-ping replaces connections the server dropped while idle. The timeout matters because
    # connecting is synchronous, so an unreachable database would block the event loop.
    return create_engine(
        normalized_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": POSTGRES_CONNECT_TIMEOUT_S},
        hide_parameters=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a synchronous session factory with ``expire_on_commit=False``."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
        class_=Session,
    )


def init_db(engine: Engine) -> None:
    """Create all ORM tables if they do not yet exist."""
    Base.metadata.create_all(bind=engine)


@contextmanager
def session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Provide a transactional SQLAlchemy session scope with automatic commit/rollback."""
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
