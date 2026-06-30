from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from backend.db.base import Base
from backend.paper_trading.persistence_models import (
    PaperPersistenceCounts,
    PaperSessionReplayResult,
    PaperSessionReplayStatus,
    calculate_paper_session_id,
    session_replay_fingerprint,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
P6C_TABLES = {
    "paper_sessions",
    "paper_orders",
    "simulated_fills",
    "paper_cash_ledger",
    "paper_position_ledger",
    "paper_reconciliation_runs",
}


def test_p6c_tables_registered_in_metadata():
    assert P6C_TABLES <= set(Base.metadata.tables)


def test_p6c_table_columns_exclude_broker_and_secret_fields():
    names = {
        column.name.lower()
        for table_name in P6C_TABLES
        for column in Base.metadata.tables[table_name].columns
    }
    forbidden = {
        "broker_order_id",
        "account_no",
        "account_number",
        "hashkey",
        "tr_id",
        "api_key",
        "access_token",
        "raw_kis_payload",
        "raw_openrouter_response",
    }
    assert not names & forbidden


def test_paper_session_id_is_deterministic(p6c_bundle):
    first = calculate_paper_session_id(
        ledger=p6c_bundle["ledger"],
        pnl=p6c_bundle["pnl"],
        reconciliation=p6c_bundle["reconciliation"],
    )
    second = calculate_paper_session_id(
        ledger=p6c_bundle["ledger"],
        pnl=p6c_bundle["pnl"],
        reconciliation=p6c_bundle["reconciliation"],
    )
    assert first == second
    assert first.startswith("PS-")


def test_replay_result_rejects_pass_with_mismatched_fingerprint():
    counts = PaperPersistenceCounts(
        orders=1,
        fills=1,
        cash_entries=2,
        position_entries=1,
        reconciliation_runs=1,
    )
    payload = {
        "paper_session_id": "PS-" + "a" * 24,
        "status": PaperSessionReplayStatus.PASS,
        "source_ledger_fingerprint": "a" * 64,
        "replay_ledger_fingerprint": "b" * 64,
        "source_pnl_fingerprint": "c" * 64,
        "replay_pnl_fingerprint": "c" * 64,
        "source_reconciliation_fingerprint": "d" * 64,
        "replay_reconciliation_fingerprint": "d" * 64,
        "counts": counts.model_dump(mode="json"),
        "reason_codes": [],
        "network_calls": 0,
        "oms_submit_attempted": False,
    }
    output = session_replay_fingerprint(payload)
    with pytest.raises(ValidationError, match="matching fingerprints"):
        PaperSessionReplayResult(
            replay_id="PSP-" + output[:24],
            replayed_at=p6c_time(),
            output_fingerprint=output,
            **payload,
        )


def test_010_migration_upgrade_and_downgrade(tmp_path):
    database_path = tmp_path / "p6c-migration.db"
    config = Config(str(PROJECT_ROOT / "db" / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "db"))
    config.attributes["sqlalchemy_url"] = (
        f"sqlite+aiosqlite:///{database_path.as_posix()}"
    )
    # Target the 010 revision explicitly so this test stays focused on the
    # paper-trading migration regardless of any later head (e.g. 011).
    command.upgrade(config, "010_paper_trading_ledger")
    with sqlite3.connect(database_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]
    assert revision == "010_paper_trading_ledger"
    assert P6C_TABLES <= tables

    command.downgrade(config, "009_database_restore_events")
    with sqlite3.connect(database_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]
    assert revision == "009_database_restore_events"
    assert not P6C_TABLES & tables


def p6c_time():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime(2026, 6, 29, 17, 30, tzinfo=ZoneInfo("Asia/Seoul"))
