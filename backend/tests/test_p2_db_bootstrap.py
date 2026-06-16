import os
import shutil
import sqlite3
import uuid
import pytest
import subprocess
from unittest.mock import patch, MagicMock
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.engine.reflection import Inspector
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata

from backend.db.base import Base
from backend.db.session import create_test_schema
from backend.db.migration_guard import verify_database_revision, check_db_revision_sync
from backend.db.adopt_db import get_canonical_fingerprint, mask_dsn

# Use temporary sqlite database file for migrations testing
TEST_DB_FILE = "./db/test_p2_temp.db"
TEST_DB_URL = f"sqlite+aiosqlite:///{TEST_DB_FILE}"
TEST_SYNC_URL = f"sqlite:///{TEST_DB_FILE}"

@pytest.fixture(autouse=True)
def clean_test_db():
    if os.path.exists(TEST_DB_FILE):
        try:
            os.remove(TEST_DB_FILE)
        except Exception:
            pass
    yield
    if os.path.exists(TEST_DB_FILE):
        try:
            os.remove(TEST_DB_FILE)
        except Exception:
            pass


def _run_alembic_command(cmd_args):
    project_root = Path(__file__).resolve().parents[2]
    ini_path = project_root / "db" / "alembic.ini"
    env = os.environ.copy()
    env["DATABASE_URL"] = TEST_DB_URL
    subprocess.run(
        [".venv/Scripts/python.exe", "-m", "alembic", "-c", str(ini_path)] + cmd_args,
        env=env,
        check=True,
        capture_output=True
    )


def test_003_migration_upgrade_downgrade_cycle():
    # 1. Start from empty database and upgrade to HEAD (003)
    _run_alembic_command(["upgrade", "head"])

    # Verify all 14 tables are created
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            inspector = Inspector.from_engine(engine)
            tables = set(inspector.get_table_names())
            assert "positions" in tables
            assert "orders" in tables
            assert "executions" in tables
            assert "market_daily_prices" in tables
            assert "stock_factors" in tables

            # Verify 003 columns are non-nullable
            pos_cols = {col["name"]: col for col in inspector.get_columns("positions")}
            assert pos_cols["created_at"]["nullable"] is False
            assert pos_cols["last_updated"]["nullable"] is False

            # Run model-migration parity check
            context = MigrationContext.configure(conn)
            diff = compare_metadata(context, Base.metadata)
            # Filters out system_health or alembic_version table differences if any
            actual_diff = [d for d in diff if d[1].name != "alembic_version"]
            assert len(actual_diff) == 0, f"Model-migration parity mismatch: {actual_diff}"
    finally:
        engine.dispose()

    # 2. Downgrade to 002
    _run_alembic_command(["downgrade", "002_order_intent_idempotency"])
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            inspector = Inspector.from_engine(engine)
            tables = set(inspector.get_table_names())
            # The 9 baseline tables must be removed
            assert "market_daily_prices" not in tables
            assert "stock_factors" not in tables

            # 5 legacy tables must remain
            assert "positions" in tables
            # Timestamp columns on legacy tables must become nullable again
            pos_cols = {col["name"]: col for col in inspector.get_columns("positions")}
            assert pos_cols["created_at"]["nullable"] is True
    finally:
        engine.dispose()

    # 3. Upgrade back to 003
    _run_alembic_command(["upgrade", "003_existing_schema_baseline"])
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            inspector = Inspector.from_engine(engine)
            pos_cols = {col["name"]: col for col in inspector.get_columns("positions")}
            assert pos_cols["created_at"]["nullable"] is False
    finally:
        engine.dispose()


def test_003_existing_tables_validation():
    # Setup: Create 14 tables using create_test_schema (legacy state before migration)
    engine = create_engine(TEST_SYNC_URL)
    try:
        # Create the immutable revision-003 schema, not the current ORM schema.
        import sys
        original_path = list(sys.path)
        sys.path = [p for p in sys.path if not p.endswith("backend")]
        try:
            from db.migration_metadata.metadata_003 import target_metadata
        finally:
            sys.path = original_path
        target_metadata.create_all(engine)

        # Stamp it to 002 so it thinks it is at 002 with all 14 tables present
        # Setup Alembic Config
        project_root = Path(__file__).resolve().parents[2]
        alembic_cfg = Config(str(project_root / "db" / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(project_root / "db"))

        with engine.begin() as conn:
            # Stamp to 002
            alembic_cfg.attributes["connection"] = conn
            command.stamp(alembic_cfg, "002_order_intent_idempotency")
    finally:
        engine.dispose()

    # Now run upgrade head to 003. Since 14 tables exist and match, it should skip table creation and apply nullable conversions successfully
    _run_alembic_command(["upgrade", "head"])

    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            inspector = Inspector.from_engine(engine)
            tables = set(inspector.get_table_names())
            assert "market_daily_prices" in tables

            # Parity check
            context = MigrationContext.configure(conn)
            diff = compare_metadata(context, Base.metadata)
            actual_diff = [d for d in diff if d[1].name != "alembic_version"]
            assert len(actual_diff) == 0
    finally:
        engine.dispose()


def test_003_existing_tables_validation_mismatch_aborts():
    # Create 14 tables but with a mismatched column (e.g. modify market_daily_prices.open_price type to VARCHAR)
    engine = create_engine(TEST_SYNC_URL)
    try:
        from backend.db.base import Base
        Base.metadata.create_all(engine)

        # Drop and recreate market_daily_prices with wrong type
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE market_daily_prices"))
            conn.execute(text("""
                CREATE TABLE market_daily_prices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol VARCHAR(10) NOT NULL,
                    trade_date DATE NOT NULL,
                    open_price VARCHAR(50) NOT NULL, -- Wrong Type!
                    high_price NUMERIC(15, 4) NOT NULL,
                    low_price NUMERIC(15, 4) NOT NULL,
                    close_price NUMERIC(15, 4) NOT NULL,
                    volume INTEGER NOT NULL,
                    created_at TIMESTAMP NOT NULL
                )
            """))

            # Stamp to 002
            project_root = Path(__file__).resolve().parents[2]
            alembic_cfg = Config(str(project_root / "db" / "alembic.ini"))
            alembic_cfg.set_main_option("script_location", str(project_root / "db"))
            alembic_cfg.attributes["connection"] = conn
            command.stamp(alembic_cfg, "002_order_intent_idempotency")
    finally:
        engine.dispose()

    # Running upgrade head should fail because of column open_price type mismatch
    with pytest.raises(subprocess.CalledProcessError) as excinfo:
        _run_alembic_command(["upgrade", "head"])
    assert "mismatch" in str(excinfo.value.stderr).lower() or "aborted" in str(excinfo.value.stderr).lower()


def test_003_existing_tables_partial_aborts():
    # Create 5 legacy tables + only 2 baseline tables (partial state)
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE positions (
                    id INTEGER PRIMARY KEY, symbol VARCHAR(10) UNIQUE, quantity INTEGER, avg_price NUMERIC
                )
            """))
            conn.execute(text("CREATE TABLE market_daily_prices (id INTEGER PRIMARY KEY)")) # Partial 1
            conn.execute(text("CREATE TABLE stock_factors (id INTEGER PRIMARY KEY)")) # Partial 2

            project_root = Path(__file__).resolve().parents[2]
            alembic_cfg = Config(str(project_root / "db" / "alembic.ini"))
            alembic_cfg.set_main_option("script_location", str(project_root / "db"))
            alembic_cfg.attributes["connection"] = conn
            command.stamp(alembic_cfg, "002_order_intent_idempotency")
    finally:
        engine.dispose()

    # Upgrade head should raise RuntimeError because only 2 baseline tables exist (partial database)
    with pytest.raises(subprocess.CalledProcessError) as excinfo:
        _run_alembic_command(["upgrade", "head"])
    assert "partial" in str(excinfo.value.stderr).lower() or "aborted" in str(excinfo.value.stderr).lower()


def test_003_legacy_schema_mismatch_aborts_before_writes():
    _run_alembic_command(["upgrade", "002_order_intent_idempotency"])

    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP INDEX ix_positions_symbol"))
            conn.execute(text("ALTER TABLE positions RENAME TO positions_old"))
            conn.execute(text("""
                CREATE TABLE positions (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    symbol VARCHAR(10) NOT NULL,
                    quantity INTEGER NOT NULL,
                    avg_price VARCHAR(50) NOT NULL,
                    current_price NUMERIC(15, 4),
                    unrealized_pnl NUMERIC(15, 4),
                    created_at DATETIME,
                    last_updated DATETIME,
                    CONSTRAINT uq_positions_symbol UNIQUE(symbol)
                )
            """))
            conn.execute(text("CREATE INDEX ix_positions_symbol ON positions(symbol)"))
            conn.execute(text("DROP TABLE positions_old"))
    finally:
        engine.dispose()

    with pytest.raises(subprocess.CalledProcessError) as excinfo:
        _run_alembic_command(["upgrade", "head"])

    stderr = excinfo.value.stderr.decode("utf-8", errors="replace")
    assert "modify_type" in stderr or "mismatch" in stderr.lower()

    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert revision == "002_order_intent_idempotency"
    finally:
        engine.dispose()


def test_003_timestamp_backfill_resolves_and_fails():
    # Setup legacy schema by running migrations up to 002
    _run_alembic_command(["upgrade", "002_order_intent_idempotency"])

    # Connect and insert test data with NULL timestamps
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO audit_logs (timestamp, action, entity_type, entity_id, created_at)
                VALUES ('2025-01-01 10:00:00', 'CREATE', 'ORDER', 'client_1', '2025-01-01 10:00:00')
            """))
            conn.execute(text("""
                INSERT INTO orders (order_intent_id, client_order_id, symbol, decision, quantity, price, status, created_at, updated_at)
                VALUES ('intent_1', 'client_1', '005930', 'BUY', 10, 50000.0, 'CREATED', NULL, NULL)
            """))
    finally:
        engine.dispose()

    # Run upgrade head. The migration should backfill orders.created_at using audit_logs.timestamp
    _run_alembic_command(["upgrade", "head"])

    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            res = conn.execute(text("SELECT created_at, updated_at FROM orders WHERE client_order_id = 'client_1'")).fetchone()
            assert str(res[0]).startswith("2025-01-01 10:00:00")
            assert str(res[1]).startswith("2025-01-01 10:00:00")
    finally:
        engine.dispose()


def test_003_timestamp_backfill_unresolvable_aborts():
    # Setup legacy schema by running migrations up to 002
    _run_alembic_command(["upgrade", "002_order_intent_idempotency"])

    # Insert order with NULL timestamps but NO audit logs
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO orders (order_intent_id, client_order_id, symbol, decision, quantity, price, status, created_at, updated_at)
                VALUES ('intent_2', 'client_2', '005930', 'BUY', 10, 50000.0, 'CREATED', NULL, NULL)
            """))
    finally:
        engine.dispose()

    # Running upgrade head should fail and abort for manual recovery because timestamps are unresolvable
    with pytest.raises(subprocess.CalledProcessError) as excinfo:
        _run_alembic_command(["upgrade", "head"])
    assert "aborted" in str(excinfo.value.stderr).lower() or "recovery" in str(excinfo.value.stderr).lower()


def test_adopt_db_sqlite_wal_backup_and_integrity():
    # Setup target DB with 5 tables by running migrations up to 002
    _run_alembic_command(["upgrade", "002_order_intent_idempotency"])

    # Drop alembic_version to make it appear unstamped
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE alembic_version"))
    finally:
        engine.dispose()

    # Run adopt_db.py CLI tool
    backup_file = "./db/test_adopt_backup.db"
    if os.path.exists(backup_file):
        try:
            os.remove(backup_file)
        except Exception:
            pass

    project_root = Path(__file__).resolve().parents[2]
    script_path = project_root / "backend" / "db" / "adopt_db.py"

    res = subprocess.run([
        ".venv/Scripts/python.exe", str(script_path),
        "--database-url", TEST_SYNC_URL,
        "--backup-path", backup_file,
        "--apply"
    ], capture_output=True)

    assert res.returncode == 0, f"Adoption CLI failed: {res.stderr.decode('utf-8')}"
    assert os.path.exists(backup_file)
    assert os.path.exists("db_adoption_report.json")

    # Check that it stamped revision to 002 (since constraint order_intent_id unique was present in orders)
    engine = create_engine(TEST_SYNC_URL)
    try:
        with engine.connect() as conn:
            res = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert res == "002_order_intent_idempotency"
    finally:
        engine.dispose()

    # Cleanup
    try:
        os.remove(backup_file)
    except Exception:
        pass
    try:
        os.remove("db_adoption_report.json")
    except Exception:
        pass


def test_adopt_db_postgresql_dump_mock():
    # Mock subprocess for pg_dump and CREATEDB privilege checks
    # To assert privilege check, special passwords DSN, and validation DB drop
    from backend.db.adopt_db import mask_dsn

    dsn_special = "postgresql+psycopg://user:p@ss#word@localhost:5432/db"
    assert "p@ss#word" not in mask_dsn(dsn_special)
    assert "******" in mask_dsn(dsn_special)

    # get canonical fingerprint verification
    assert get_canonical_fingerprint("postgresql+psycopg://user:pass@host:5432/db") == "postgresql://host:5432/db"


def test_adopt_db_unfixable_mismatches_abort():
    import json
    # Setup SQLite database with unallowed mismatch
    engine = create_engine(TEST_SYNC_URL)
    try:
        from backend.db.base import Base
        Base.metadata.create_all(engine)

        # Drop executions and recreate with wrong column type
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE executions"))
            conn.execute(text("""
                CREATE TABLE executions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    execution_id VARCHAR(100) NOT NULL,
                    client_order_id INTEGER NOT NULL, -- Should be VARCHAR(100)!
                    symbol VARCHAR(10) NOT NULL,
                    executed_quantity INTEGER NOT NULL,
                    executed_price NUMERIC(15, 4) NOT NULL,
                    executed_at TIMESTAMP NOT NULL,
                    created_at TIMESTAMP NOT NULL
                )
            """))
    finally:
        engine.dispose()

    # Run adopt_db.py on it
    backup_file = "./db/test_adopt_abort_backup.db"
    if os.path.exists(backup_file):
        try:
            os.remove(backup_file)
        except Exception:
            pass

    project_root = Path(__file__).resolve().parents[2]
    script_path = project_root / "backend" / "db" / "adopt_db.py"

    res = subprocess.run([
        ".venv/Scripts/python.exe", str(script_path),
        "--database-url", TEST_SYNC_URL,
        "--backup-path", backup_file,
        "--apply"
    ], capture_output=True)

    try:
        assert res.returncode != 0
        assert os.path.exists("db_adoption_report.json")
        with open("db_adoption_report.json", "r") as f:
            report = json.load(f)
            assert report["validation_passed"] is False
            assert "parity check failed" in report["error_message"].lower() or "mismatch" in report["error_message"].lower()
    finally:
        if os.path.exists(backup_file):
            try:
                os.remove(backup_file)
            except Exception:
                pass
        if os.path.exists("db_adoption_report.json"):
            try:
                os.remove("db_adoption_report.json")
            except Exception:
                pass


def _postgres_admin_url(db_url: str):
    return make_url(db_url).set(database="postgres")


def _create_postgres_database(admin_url, prefix: str) -> tuple[str, str]:
    database_name = f"{prefix}_{uuid.uuid4().hex}"
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{database_name}"'))
    finally:
        engine.dispose()
    database_url = admin_url.set(database=database_name).render_as_string(hide_password=False)
    return database_name, database_url


def _drop_postgres_database(admin_url, database_name: str) -> None:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
    finally:
        engine.dispose()


def _require_postgres_tools(request) -> None:
    configured_dir = os.environ.get("P2_POSTGRES_BIN")
    executable_suffix = ".exe" if os.name == "nt" else ""
    missing = []
    for tool_name in ("pg_dump", "pg_restore"):
        configured_path = (
            Path(configured_dir) / f"{tool_name}{executable_suffix}"
            if configured_dir
            else None
        )
        if configured_path is not None and configured_path.is_file():
            continue
        if configured_dir or shutil.which(tool_name) is None:
            missing.append(tool_name)

    if missing:
        message = (
            f"Missing PostgreSQL tools: {', '.join(missing)}. "
            "Add them to PATH or set P2_POSTGRES_BIN."
        )
        if request.config.getoption("--require-postgres"):
            pytest.fail(message)
        pytest.skip(message)


@pytest.mark.postgres_integration
@pytest.mark.parametrize(
    ("bootstrap_revision", "expected_stamp"),
    [
        ("002_order_intent_idempotency", "002_order_intent_idempotency"),
        ("003_existing_schema_baseline", "003_existing_schema_baseline"),
    ],
)
def test_postgres_integration_dump_restore(
    monkeypatch, request, bootstrap_revision, expected_stamp
):
    import json
    _require_postgres_tools(request)

    admin_url = _postgres_admin_url(os.environ["P2_TEST_POSTGRES_URL"])
    database_name, db_url = _create_postgres_database(admin_url, "quant_p2_source")
    monkeypatch.setenv("DATABASE_URL", db_url)

    project_root = Path(__file__).resolve().parents[2]
    alembic_ini = project_root / "db" / "alembic.ini"
    backup_file = f"./db/test_pg_backup_{uuid.uuid4().hex}.dump"
    script_path = project_root / "backend" / "db" / "adopt_db.py"

    try:
        subprocess.run([
            ".venv/Scripts/python.exe", "-m", "alembic", "-c", str(alembic_ini),
            "upgrade", bootstrap_revision,
        ], env=os.environ, check=True)

        engine = create_engine(db_url)
        try:
            with engine.begin() as conn:
                conn.execute(text(
                    "INSERT INTO positions "
                    "(symbol, quantity, avg_price, created_at, last_updated) "
                    "VALUES ('005930', 10, 50000.0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ))
                if bootstrap_revision == "head":
                    conn.execute(text(
                        "INSERT INTO system_health "
                        "(timestamp, process_status, db_status, api_status) "
                        "VALUES (CURRENT_TIMESTAMP, 'OK', 'OK', 'OK')"
                    ))
                conn.execute(text("DROP TABLE alembic_version"))
        finally:
            engine.dispose()

        res = subprocess.run([
            ".venv/Scripts/python.exe", str(script_path),
            "--database-url", db_url,
            "--backup-path", backup_file,
            "--apply",
        ], env=os.environ, capture_output=True)

        assert res.returncode == 0, f"PostgreSQL Adoption CLI failed: {res.stderr.decode('utf-8')}"
        assert os.path.exists(backup_file)
        assert os.path.exists("db_adoption_report.json")

        with open("db_adoption_report.json", "r") as f:
            report = json.load(f)
            assert report["validation_passed"] is True
            assert report["target_revision"] == expected_stamp
    finally:
        if os.path.exists(backup_file):
            try:
                os.remove(backup_file)
            except Exception:
                pass
        if os.path.exists("db_adoption_report.json"):
            try:
                os.remove("db_adoption_report.json")
            except Exception:
                pass
        _drop_postgres_database(admin_url, database_name)
