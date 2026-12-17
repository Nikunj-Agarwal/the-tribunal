"""Database models, session factory, and repository exports."""

from __future__ import annotations

from src.db.models import (
    AgentOutputRecord,
    Base,
    CaseRecord,
    HumanJudgmentRecord,
    LedgerEntryRecord,
    RunRecord,
    UTCDateTime,
)
from src.db.repository import (
    SpendSummary,
    create_run,
    get_human_judgment,
    get_or_create_case,
    get_run,
    get_spend_summary,
    list_agent_outputs,
    list_ledger_entries,
    list_runs,
    record_ledger_entry,
    update_run_status,
    upsert_agent_output,
    upsert_human_judgment,
)
from src.db.session import (
    DEFAULT_DATABASE_URL,
    create_db_engine,
    create_session_factory,
    ensure_sqlite_directory,
    get_database_url,
    init_db,
    normalize_database_url,
    session_scope,
)

__all__ = [
    "DEFAULT_DATABASE_URL",
    "AgentOutputRecord",
    "Base",
    "CaseRecord",
    "HumanJudgmentRecord",
    "LedgerEntryRecord",
    "RunRecord",
    "SpendSummary",
    "UTCDateTime",
    "create_db_engine",
    "create_run",
    "create_session_factory",
    "ensure_sqlite_directory",
    "get_database_url",
    "get_human_judgment",
    "get_or_create_case",
    "get_run",
    "get_spend_summary",
    "init_db",
    "list_agent_outputs",
    "list_ledger_entries",
    "list_runs",
    "normalize_database_url",
    "record_ledger_entry",
    "session_scope",
    "update_run_status",
    "upsert_agent_output",
    "upsert_human_judgment",
]
