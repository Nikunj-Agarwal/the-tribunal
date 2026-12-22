"""Manual-only live smoke verification CLI (never run by pytest)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence

from dotenv import load_dotenv

from src.core.assets import load_asset_bundle, load_models_config
from src.core.logging import configure_logging, redact_secrets
from src.core.openrouter import (
    API_KEY_ENV_VARS,
    BudgetExceededError,
    OpenRouterClient,
    OpenRouterError,
    preset_providers,
)
from src.db.repository import (
    create_run,
    get_or_create_case,
    get_run,
    list_ledger_entries,
    update_run_status,
)
from src.db.session import (
    create_db_engine,
    create_session_factory,
    init_db,
    session_scope,
)


async def _execute_smoke(preset_name: str) -> int:
    load_dotenv()
    bundle = load_asset_bundle()
    for provider in preset_providers(bundle.models_config.data.presets[preset_name]):
        env_name = API_KEY_ENV_VARS[provider]
        if not os.environ.get(env_name, "").strip():
            print(
                f"ERROR: {env_name} is missing. "
                "Set it in .env or environment before running smoke_openrouter.",
                file=sys.stderr,
            )
            return 1

    configure_logging()
    engine = create_db_engine()
    init_db(engine)
    session_factory = create_session_factory(engine)

    canonical_case = bundle.canonical_case.data
    jon_role = bundle.advocates["jon_snow"].data

    with session_scope(session_factory) as session:
        case_record = get_or_create_case(session, canonical_case)
        run_record = create_run(
            session,
            case_record_id=case_record.id,
            preset_name=preset_name,
            gate_b_enabled=False,
            status="RUNNING_STAGE_1",
        )
        run_id = run_record.id

    client = OpenRouterClient(
        session_factory=session_factory,
        models_config=bundle.models_config.data,
    )

    try:
        result = await client.call_advocate(
            canonical_case,
            jon_role,
            preset_name=preset_name,
            run_id=run_id,
        )
    except BudgetExceededError as exc:
        with session_scope(session_factory) as session:
            update_run_status(session, run_id, "BUDGET_EXCEEDED", error_message=str(exc))
            ledger_rows = list_ledger_entries(session, run_id=run_id)
        print(
            f"status=BUDGET_EXCEEDED run_id={run_id} error={redact_secrets(str(exc))}",
            file=sys.stderr,
        )
        print(f"persisted_ledger_entries={len(ledger_rows)}")
        return 1
    except OpenRouterError as exc:
        with session_scope(session_factory) as session:
            update_run_status(session, run_id, "FAILED_STAGE_1", error_message=str(exc))
            ledger_rows = list_ledger_entries(session, run_id=run_id)
        print(f"status=FAILED run_id={run_id} error={redact_secrets(str(exc))}", file=sys.stderr)
        print(f"persisted_ledger_entries={len(ledger_rows)}")
        return 1

    final_run_status = "COMPLETED" if result.status == "PASSED" else "FAILED_STAGE_1"
    with session_scope(session_factory) as session:
        update_run_status(
            session,
            run_id,
            final_run_status,
            error_message=result.error_message,
        )
        persisted_run = get_run(session, run_id)
        ledger_rows = list_ledger_entries(session, run_id=run_id)

    print(f"run_id={run_id} preset={preset_name}")
    print(f"role_id={result.role_id} role_version={result.role_version} model_id={result.model_id}")
    print(f"status={result.status} attempt_count={result.attempt_count}")
    print(f"tokens_in={result.total_tokens_in}")
    print(f"tokens_out={result.total_tokens_out}")
    print(f"usage.cost={result.total_cost_usd:.6f}")
    if persisted_run is not None:
        print(f"run.total_cost_usd={persisted_run.total_cost_usd:.6f}")
    print(f"ledger_entries ({len(ledger_rows)}):")
    for row in ledger_rows:
        print(
            "  "
            f"id={row.id} status={row.status} model_id={row.model_id} "
            f"tokens_in={row.tokens_in} tokens_out={row.tokens_out} "
            f"cost_usd={row.cost_usd:.6f} latency_ms={row.latency_ms} "
            f"error_code={row.error_code}"
        )

    if result.status != "PASSED":
        print(
            f"ERROR: smoke advocate call failed [{result.error_code}]: "
            f"{redact_secrets(result.error_message or '')}",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for manual live OpenRouter smoke check."""
    parser = argparse.ArgumentParser(description="Run one live advocate call.")
    parser.add_argument(
        "--preset",
        choices=sorted(load_models_config().data.presets),
        default="free",
        help="model preset to route through (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    return asyncio.run(_execute_smoke(args.preset))


if __name__ == "__main__":
    raise SystemExit(main())
