import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = PROJECT_ROOT / "db" / "alembic.ini"
NEW_TABLES = {
    "collection_manifests",
    "market_raw_data",
    "corporate_actions",
    "corporate_disclosures",
    "disclosure_corrections",
    "financial_reports",
    "financial_facts",
    "stock_status_events",
    "factor_snapshots",
    "active_factor_snapshot",
    "market_regime_snapshots",
}


def _run_alembic(database_url: str, *arguments: str) -> None:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = database_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI), *arguments],
        cwd=PROJECT_ROOT,
        env=environment,
        check=True,
        capture_output=True,
    )


def _sync_url(database_url: str) -> str:
    url = make_url(database_url)
    if url.drivername in {"postgresql+asyncpg", "postgres+asyncpg"}:
        url = url.set(drivername="postgresql+psycopg")
    elif url.drivername == "sqlite+aiosqlite":
        url = url.set(drivername="sqlite")
    return url.render_as_string(hide_password=False)


def _async_url(database_url: str) -> str:
    url = make_url(database_url)
    if url.drivername in {"postgresql", "postgres", "postgresql+psycopg"}:
        url = url.set(drivername="postgresql+asyncpg")
    return url.render_as_string(hide_password=False)


def _assert_revision_004(database_url: str) -> None:
    engine = create_engine(_sync_url(database_url))
    try:
        inspector = inspect(engine)
        assert NEW_TABLES.issubset(inspector.get_table_names())
        assert inspector.get_pk_constraint("active_factor_snapshot")[
            "constrained_columns"
        ] == ["trade_date", "strategy_version"]
        with engine.connect() as connection:
            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        assert revision == "004_p2_data_signals"
    finally:
        engine.dispose()


def test_004_sqlite_upgrade_downgrade_cycle(tmp_path):
    database_path = tmp_path / "p2_migration.db"
    async_url = f"sqlite+aiosqlite:///{database_path.as_posix()}"

    _run_alembic(async_url, "upgrade", "004_p2_data_signals")
    _assert_revision_004(async_url)
    _run_alembic(async_url, "downgrade", "003_existing_schema_baseline")

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        inspector = inspect(engine)
        assert NEW_TABLES.isdisjoint(inspector.get_table_names())
        assert "snapshot_id" not in {
            column["name"] for column in inspector.get_columns("stock_factors")
        }
    finally:
        engine.dispose()

    _run_alembic(async_url, "upgrade", "004_p2_data_signals")
    _assert_revision_004(async_url)


@pytest.mark.postgres_integration
def test_004_postgresql_upgrade_downgrade_cycle():
    configured_url = os.environ["P2_TEST_POSTGRES_URL"]
    admin_url = make_url(_sync_url(configured_url)).set(database="postgres")
    database_name = f"quant_p2_pr2_{uuid.uuid4().hex}"
    admin_engine = create_engine(
        admin_url.render_as_string(hide_password=False), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin_engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{database_name}"'))
        database_url = admin_url.set(database=database_name).render_as_string(
            hide_password=False
        )
        async_url = _async_url(database_url)
        _run_alembic(async_url, "upgrade", "004_p2_data_signals")
        _assert_revision_004(database_url)
        _run_alembic(async_url, "downgrade", "003_existing_schema_baseline")
        _run_alembic(async_url, "upgrade", "004_p2_data_signals")
        _assert_revision_004(database_url)
    finally:
        with admin_engine.connect() as connection:
            connection.execute(
                text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
            )
        admin_engine.dispose()
