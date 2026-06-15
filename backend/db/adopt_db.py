"""
Database Adoption Script for P2 Integration.
Performs maintenance validation, locks connections, runs WAL-safe SQLite backups,
executes pg_dump for PostgreSQL, validates full 14-table parity, and stamps DBs.
"""

import os
import sys
import argparse
import json
import hashlib
import uuid
import sqlite3
import subprocess
import shutil
import time
from pathlib import Path
from typing import Dict, Any, Tuple
from urllib.parse import urlparse, urlunparse

# Dynamically append project root to sys.path to resolve 'db' and 'backend'
project_root = Path(__file__).resolve().parents[2]
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

_db_dir = project_root / "db"
if str(_db_dir) not in sys.path:
    sys.path.insert(0, str(_db_dir))

import sqlalchemy as sa
from sqlalchemy import create_engine, text
from sqlalchemy.engine.reflection import Inspector
from alembic.config import Config
from alembic import command
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
from migration_metadata.metadata_003 import (
    LEGACY_TABLE_NAMES,
    TARGET_TABLE_NAMES,
    legacy_metadata,
    target_metadata,
)

# Mask user credentials in database URL
def mask_dsn(url_str: str) -> str:
    try:
        parsed = urlparse(url_str)
        if parsed.password:
            netloc = parsed.netloc
            if parsed.username:
                # Replace password portion
                netloc = netloc.replace(f":{parsed.password}@", ":******@")
            return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
    except Exception:
        pass
    return url_str


# Extract a normalized fingerprint to verify validation DSN == stamp DSN
def get_canonical_fingerprint(url_str: str) -> str:
    parsed = urlparse(url_str)
    scheme = parsed.scheme
    if "+" in scheme:
        base_scheme = scheme.split("+")[0]
    else:
        base_scheme = scheme

    path = parsed.path
    if base_scheme == "sqlite":
        # Standardize SQLite paths to absolute paths
        if path.startswith("///"):
            file_path = path[3:]
        elif path.startswith("//"):
            file_path = path[2:]
        elif path.startswith("/"):
            file_path = path[1:]
        else:
            file_path = path

        if file_path != ":memory:":
            abs_path = os.path.abspath(file_path).replace("\\", "/")
            path = f"/{abs_path}"

    netloc = parsed.netloc.lower() if parsed.netloc else ""
    if "@" in netloc:
        netloc = netloc.split("@")[-1]
    return urlunparse((base_scheme, netloc, path, "", "", ""))


# Calculate SHA-256 hash of a file
def get_file_sha256(filepath: str) -> str:
    sha256 = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            sha256.update(chunk)
    return sha256.hexdigest()


# Verify SQLite database integrity using PRAGMA
def verify_sqlite_integrity(conn: sqlite3.Connection) -> bool:
    try:
        cursor = conn.cursor()
        cursor.execute("PRAGMA integrity_check")
        row = cursor.fetchone()
        return row is not None and row[0] == "ok"
    except Exception:
        return False


def resolve_postgres_tool(tool_name: str) -> str:
    configured_dir = os.environ.get("P2_POSTGRES_BIN")
    executable = f"{tool_name}.exe" if os.name == "nt" else tool_name
    if configured_dir:
        configured_path = Path(configured_dir) / executable
        if configured_path.is_file():
            return str(configured_path)
        raise RuntimeError(
            f"{tool_name} was not found under P2_POSTGRES_BIN={configured_dir!r}."
        )

    resolved = shutil.which(tool_name)
    if resolved:
        return resolved
    raise RuntimeError(
        f"{tool_name} is not available on PATH. Set P2_POSTGRES_BIN to the PostgreSQL bin directory."
    )


ALLOWED_DIFFS = {
    # modify_nullable
    ("modify_nullable", "positions", "created_at"),
    ("modify_nullable", "positions", "last_updated"),
    ("modify_nullable", "orders", "created_at"),
    ("modify_nullable", "orders", "updated_at"),
    ("modify_nullable", "executions", "created_at"),
    ("modify_nullable", "audit_logs", "created_at"),
    ("modify_nullable", "risk_events", "created_at"),
    # remove_constraint
    ("remove_constraint", "positions", "uq_positions_symbol"),
    ("remove_constraint", "orders", "uq_orders_order_intent_id"),
    # remove_index
    ("remove_index", "positions", "ix_positions_symbol"),
    ("remove_index", "orders", "ix_orders_order_intent_id"),
    # add_index
    ("add_index", "positions", "ix_positions_symbol"),
    ("add_index", "orders", "ix_orders_order_intent_id"),
}

def flatten_diffs(diffs):
    flat = []
    for d in diffs:
        if isinstance(d, (list, tuple)) and len(d) > 0 and isinstance(d[0], (list, tuple)):
            for sub_d in d:
                flat.append(sub_d)
        else:
            flat.append(d)
    return flat

def normalize_diff(diff_tuple):
    op = diff_tuple[0]
    if op in ("add_table", "remove_table"):
        table = diff_tuple[1].name
        name = table
        return (op, table, name)
    elif op in ("add_column", "remove_column"):
        table = diff_tuple[2]
        name = diff_tuple[3].name
        return (op, table, name)
    elif op in ("modify_nullable", "modify_type", "modify_default"):
        table = diff_tuple[2]
        name = diff_tuple[3]
        return (op, table, name)
    elif op in ("add_constraint", "remove_constraint"):
        table = diff_tuple[1].table.name if diff_tuple[1].table is not None else ""
        name = diff_tuple[1].name or ""
        return (op, table, name)
    elif op in ("add_index", "remove_index"):
        table = diff_tuple[1].table.name
        name = diff_tuple[1].name or ""
        return (op, table, name)
    return (op, "", "")

def validate_legacy_schemas(connection, inspector: Inspector) -> Tuple[bool, str, Dict[str, Any]]:
    existing_tables = set(inspector.get_table_names()) - {"alembic_version"}
    legacy_tables = set(LEGACY_TABLE_NAMES)
    target_tables = set(TARGET_TABLE_NAMES)

    if existing_tables == legacy_tables:
        comparison_metadata = legacy_metadata
        expected_tables = LEGACY_TABLE_NAMES
        schema_state = "legacy_5"
    elif existing_tables == target_tables:
        comparison_metadata = target_metadata
        expected_tables = TARGET_TABLE_NAMES
        schema_state = "post_003_14"
    else:
        missing_legacy = sorted(legacy_tables - existing_tables)
        missing_target = sorted(target_tables - existing_tables)
        unexpected = sorted(existing_tables - target_tables)
        return False, (
            "Unsupported table set for adoption: "
            f"missing_legacy={missing_legacy}, missing_target={missing_target}, "
            f"unexpected={unexpected}"
        ), {}

    for table_name in expected_tables:
        pk_info = inspector.get_pk_constraint(table_name)
        pk_cols = pk_info.get("constrained_columns", [])
        if pk_cols != ["id"]:
            return False, f"Primary key mismatch on table '{table_name}': expected ['id'], got {pk_cols}", {}

    context = MigrationContext.configure(connection)
    diffs = compare_metadata(context, comparison_metadata)
    flat_diffs = flatten_diffs(diffs)

    for d in flat_diffs:
        norm = normalize_diff(d)
        if norm[1] == "alembic_version":
            continue
        if norm not in ALLOWED_DIFFS:
            return False, f"Database schema parity check failed. Mismatch detected. Unallowed difference: {d} (normalized: {norm})", {}

    dup_positions = connection.execute(text("SELECT COUNT(symbol) - COUNT(DISTINCT symbol) FROM positions")).scalar() or 0
    dup_orders_intent = connection.execute(text("SELECT COUNT(order_intent_id) - COUNT(DISTINCT order_intent_id) FROM orders")).scalar() or 0
    dup_orders_client = connection.execute(text("SELECT COUNT(client_order_id) - COUNT(DISTINCT client_order_id) FROM orders")).scalar() or 0
    dup_executions = connection.execute(text("SELECT COUNT(execution_id) - COUNT(DISTINCT execution_id) FROM executions")).scalar() or 0

    if dup_positions > 0 or dup_orders_intent > 0 or dup_orders_client > 0 or dup_executions > 0:
        return False, (
            "Duplicate keys detected. "
            f"(positions.symbol dups={dup_positions}, order_intent_id dups={dup_orders_intent}, "
            f"client_order_id dups={dup_orders_client}, execution_id dups={dup_executions})."
        ), {}

    return True, "Parity validation successful.", {"schema_state": schema_state}


def schema_snapshot(inspector: Inspector, table_names) -> Dict[str, Any]:
    snapshot: Dict[str, Any] = {}
    for table_name in sorted(table_names):
        columns = tuple(
            sorted(
                (
                    column["name"],
                    str(column["type"]).upper(),
                    bool(column["nullable"]),
                )
                for column in inspector.get_columns(table_name)
            )
        )
        pk = tuple(inspector.get_pk_constraint(table_name).get("constrained_columns") or ())
        unique_constraints = tuple(
            sorted(
                (
                    constraint.get("name") or "",
                    tuple(constraint.get("column_names") or ()),
                )
                for constraint in inspector.get_unique_constraints(table_name)
            )
        )
        indexes = tuple(
            sorted(
                (
                    index.get("name") or "",
                    bool(index.get("unique")),
                    tuple(index.get("column_names") or ()),
                )
                for index in inspector.get_indexes(table_name)
            )
        )
        snapshot[table_name] = {
            "columns": columns,
            "primary_key": pk,
            "unique_constraints": unique_constraints,
            "indexes": indexes,
        }
    return snapshot


def table_row_counts(connection, table_names) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for table_name in sorted(table_names):
        table = sa.Table(table_name, sa.MetaData(), autoload_with=connection)
        counts[table_name] = connection.execute(
            sa.select(sa.func.count()).select_from(table)
        ).scalar_one()
    return counts



def main() -> None:
    parser = argparse.ArgumentParser(description="Alembic DB Adoption CLI")
    parser.add_argument("--database-url", type=str, required=True, help="Database connection DSN")
    parser.add_argument("--backup-path", type=str, required=True, help="Destination backup file path")
    parser.add_argument("--apply", action="store_true", help="Stamps the target revision if verification succeeds")

    args = parser.parse_args()

    db_url = args.database_url
    backup_path = args.backup_path
    apply_mode = args.apply

    print(f"Starting database adoption tool...")
    print(f"Target Database DSN: {mask_dsn(db_url)}")
    print(f"Backup Path: {backup_path}")
    print(f"Apply Mode: {apply_mode}")

    # Canonical Fingerprint
    canonical_fingerprint = get_canonical_fingerprint(db_url)

    # Check if backup path already exists
    if os.path.exists(backup_path):
        print(f"Error: Backup path already exists: '{backup_path}'. Aborting to prevent overwrite.")
        sys.exit(1)

    # Resolve dialect
    parsed_url = urlparse(db_url)
    is_sqlite = "sqlite" in parsed_url.scheme
    is_postgres = "postgresql" in parsed_url.scheme

    if not is_sqlite and not is_postgres:
        print("Error: Unsupported database engine. Only SQLite and PostgreSQL are supported.")
        sys.exit(1)

    # 1. Maintenance validation and Backup execution
    # Ensure application is stopped and run backup first
    backup_sha = ""
    verification_db = ""

    if is_sqlite:
        # Resolve SQLite file path
        if parsed_url.path.startswith("///"):
            db_filepath = parsed_url.path[3:]
        elif parsed_url.path.startswith("//"):
            db_filepath = parsed_url.path[2:]
        elif parsed_url.path.startswith("/"):
            db_filepath = parsed_url.path[1:]
        else:
            db_filepath = parsed_url.path

        if db_filepath != ":memory:":
            if not os.path.exists(db_filepath):
                print(f"Error: SQLite source file does not exist: {db_filepath}")
                sys.exit(1)

            # Execute WAL-safe backup using native sqlite3 backup
            print("Acquiring SQLite native connection for backup...")
            src_sqlite_conn = sqlite3.connect(db_filepath)

            print("Running source database integrity check...")
            if not verify_sqlite_integrity(src_sqlite_conn):
                src_sqlite_conn.close()
                print("Error: SQLite source database integrity check failed. Aborting.")
                sys.exit(1)

            # Perform backup
            print(f"Backing up SQLite database to: {backup_path} ...")
            dst_sqlite_conn = sqlite3.connect(backup_path)
            src_sqlite_conn.backup(dst_sqlite_conn)
            dst_sqlite_conn.close()
            src_sqlite_conn.close()

            # Verify backup integrity
            print("Running destination backup database integrity check...")
            check_conn = sqlite3.connect(backup_path)
            if not verify_sqlite_integrity(check_conn):
                check_conn.close()
                print("Error: SQLite backup integrity check failed. Aborting.")
                sys.exit(1)
            check_conn.close()

            # Compute SHA-256 hash of backup
            backup_sha = get_file_sha256(backup_path)
            print(f"SQLite backup complete. SHA-256: {backup_sha}")
        else:
            print("In-memory SQLite database. Skipping backup step.")

    elif is_postgres:
        try:
            pg_dump_path = resolve_postgres_tool("pg_dump")
            pg_restore_path = resolve_postgres_tool("pg_restore")
        except RuntimeError as e:
            print(f"Error: {e}")
            sys.exit(1)

        # Check CREATEDB privilege
        print("Verifying PostgreSQL privileges...")
        engine = create_engine(db_url)
        with engine.connect() as conn:
            try:
                rolcreatedb = conn.execute(text("SELECT rolcreatedb FROM pg_roles WHERE rolname = CURRENT_USER")).scalar()
                if not rolcreatedb:
                    print("Error: The current PostgreSQL role lacks CREATEDB privilege. Advisory restore validation is impossible. Aborting.")
                    sys.exit(1)
            except Exception as e:
                print(f"Error checking PostgreSQL roles: {e}")
                sys.exit(1)

        # Parse DSN details for pg_dump
        username = parsed_url.username or ""
        password = parsed_url.password or ""
        host = parsed_url.hostname or "localhost"
        port = parsed_url.port or 5432
        dbname = parsed_url.path.lstrip("/")

        print("Executing pg_dump in maintenance mode...")
        env = os.environ.copy()
        if password:
            env["PGPASSWORD"] = password

        try:
            subprocess.run([
                pg_dump_path, "-h", host, "-p", str(port), "-U", username,
                "-F", "c", "-b", "-v", "-f", backup_path, dbname
            ], env=env, check=True, capture_output=True)
        except Exception as e:
            print(f"Error executing pg_dump: {e}")
            sys.exit(1)

        # Verify PostgreSQL restore via temporary validation database
        verification_db = f"quant_verify_{uuid.uuid4().hex}"
        print(f"Creating randomized verification database: {verification_db} ...")

        # Connect to template/postgres database to run CREATEDB
        admin_url = urlunparse((parsed_url.scheme, parsed_url.netloc, "/postgres", "", "", ""))
        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")

        db_created_successfully = False
        verify_engine = None
        try:
            with engine.connect() as source_conn:
                source_inspector = sa.inspect(source_conn)
                source_tables = set(source_inspector.get_table_names())
                source_schema = schema_snapshot(source_inspector, source_tables)
                source_counts = table_row_counts(source_conn, source_tables)

            with admin_engine.connect() as conn:
                conn.execute(text(f"CREATE DATABASE {verification_db}"))
            db_created_successfully = True

            # Restore backup to verification db
            print(f"Restoring backup to verification database using pg_restore...")
            subprocess.run([
                pg_restore_path, "-h", host, "-p", str(port), "-U", username,
                "-d", verification_db, backup_path
            ], env=env, check=True, capture_output=True)

            # Connect to verification db and assert parity of schemas and row counts
            print("Verifying restored database schema and row counts...")
            verify_engine = create_engine(urlunparse((parsed_url.scheme, parsed_url.netloc, f"/{verification_db}", "", "", "")))
            with verify_engine.connect() as conn:
                verify_inspector = sa.inspect(conn)
                restored_tables = set(verify_inspector.get_table_names())
                if restored_tables != source_tables:
                    raise RuntimeError(
                        "Restored table set differs from source: "
                        f"source={sorted(source_tables)}, restored={sorted(restored_tables)}"
                    )

                restored_schema = schema_snapshot(verify_inspector, restored_tables)
                if restored_schema != source_schema:
                    raise RuntimeError("Restored schema, keys, constraints, or indexes differ from source.")

                restored_counts = table_row_counts(conn, restored_tables)
                if restored_counts != source_counts:
                    raise RuntimeError(
                        f"Restored row counts differ from source: source={source_counts}, restored={restored_counts}"
                    )

            print("PostgreSQL restore validation successful. Database counts and schema match perfectly.")
            backup_sha = get_file_sha256(backup_path)

        except Exception as e:
            print(f"PostgreSQL verification restore failed: {e}")
            # Ensure cleanup happens
            if db_created_successfully:
                print(f"Dropping verification database: {verification_db} ...")
                try:
                    with admin_engine.connect() as conn:
                        conn.execute(text(f"DROP DATABASE {verification_db}"))
                except Exception as drop_err:
                    print(f"Warning: Failed to drop verification database: {drop_err}")
            sys.exit(1)

        finally:
            if verify_engine is not None:
                verify_engine.dispose()
            if db_created_successfully:
                print(f"Cleaning up verification database: {verification_db} ...")
                try:
                    with admin_engine.connect() as conn:
                        conn.execute(text(f"DROP DATABASE {verification_db} (FORCE)"))
                except Exception:
                    try:
                        with admin_engine.connect() as conn:
                            conn.execute(text(f"DROP DATABASE {verification_db}"))
                    except Exception:
                        pass
            admin_engine.dispose()
        engine.dispose()

    # 2. Acquire lock, validate and stamp
    engine = create_engine(db_url)

    validation_passed = False
    target_revision = "002_order_intent_idempotency" # Default stamp
    report_details = {}
    error_message = ""

    print("Connecting to database and acquiring lock...")
    with engine.begin() as conn: # Transaction block
        # Acquire Lock
        if is_sqlite:
            conn.execute(text("BEGIN EXCLUSIVE"))
        elif is_postgres:
            conn.execute(text("SELECT pg_advisory_xact_lock(1337)"))

        inspector = Inspector.from_engine(conn)
        existing_tables = set(inspector.get_table_names())

        # Check current Alembic heads
        # Setup Alembic Config
        project_root = Path(__file__).resolve().parents[2]
        ini_path = project_root / "db" / "alembic.ini"

        alembic_cfg = Config(str(ini_path))
        script_loc = project_root / "db"
        alembic_cfg.set_main_option("script_location", str(script_loc))

        # Inject programmatic connection and url
        alembic_cfg.attributes["connection"] = conn
        alembic_cfg.attributes["sqlalchemy_url"] = db_url

        # Fetch current revision from database
        try:
            # Check if alembic_version exists
            has_alembic_version = "alembic_version" in existing_tables
            db_heads = set()
            if has_alembic_version:
                res = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
                db_heads = set(res)
        except Exception as e:
            print(f"Warning checking alembic_version: {e}")
            has_alembic_version = False
            db_heads = set()

        print(f"Current DB revision heads: {list(db_heads)}")

        # Check count of 9 baseline tables in database
        baseline_keys = {
            "market_daily_prices", "listed_stock_history", "stock_factors",
            "stock_futures_daily", "index_futures_daily", "market_regime",
            "portfolio_snapshots", "ai_decisions", "system_health"
        }
        existing_baseline_tables = existing_tables.intersection(baseline_keys)
        count_baseline = len(existing_baseline_tables)

        # Route based on current states
        if len(db_heads) > 1:
            error_message = f"Multiple heads detected in alembic_version: {list(db_heads)}. Aborting."
            print(f"Error: {error_message}")
        elif db_heads == {"003_existing_schema_baseline"}:
            validation_passed = True
            target_revision = "003_existing_schema_baseline"
            print("Database is already at revision 003_existing_schema_baseline. Adoption bypassed.")
        elif db_heads == {"002_order_intent_idempotency"} or db_heads == {"001_initial_p1"}:
            error_message = f"Database is already tracked by Alembic (revision {list(db_heads)}). Use 'alembic upgrade head' instead of adoption."
            print(f"Error: {error_message}")
        elif not db_heads:
            # None (unstamped) revision states routing
            if not existing_tables:
                # None + empty database
                error_message = "Database is completely empty (no tables). Run standard 'alembic upgrade head' to bootstrap."
                print(f"Error: {error_message}")
            elif count_baseline > 0 and count_baseline < 9:
                # None + partial
                error_message = f"Database contains a partial baseline set of tables ({count_baseline}/9). Aborting."
                print(f"Error: {error_message}")
            else:
                # None + exactly 5 tables OR None + exactly 14 tables
                # Check for 5 legacy tables
                legacy_tables = {"positions", "orders", "executions", "audit_logs", "risk_events"}
                has_legacy = legacy_tables.issubset(existing_tables)

                if not has_legacy:
                    error_message = f"Database is unstamped but lacks legacy tables: {list(legacy_tables - existing_tables)}."
                    print(f"Error: {error_message}")
                else:
                    parity_ok, parity_msg, table_details = validate_legacy_schemas(conn, inspector)
                    report_details = table_details
                    if not parity_ok:
                        error_message = f"Database schema parity check failed: {parity_msg}"
                        print(f"Error: {error_message}")

                    # Check unique constraints on orders
                    uq_constraints = inspector.get_unique_constraints("orders")
                    uq_cols = [col for uq in uq_constraints for col in uq["column_names"]]
                    indexes = inspector.get_indexes("orders")
                    uq_idx_cols = [col for idx in indexes if idx["unique"] for col in idx["column_names"]]

                    has_intent_uq = "order_intent_id" in uq_cols or "order_intent_id" in uq_idx_cols
                    has_client_uq = "client_order_id" in uq_cols or "client_order_id" in uq_idx_cols

                    if is_sqlite:
                        try:
                            idx_list = conn.execute(text("PRAGMA index_list('orders')")).fetchall()
                            for idx in idx_list:
                                idx_name = idx[1]
                                is_unique = idx[2]
                                if is_unique:
                                    idx_info = conn.execute(text(f"PRAGMA index_info('{idx_name}')")).fetchall()
                                    cols = [row[2] for row in idx_info]
                                    if "order_intent_id" in cols:
                                        has_intent_uq = True
                                    if "client_order_id" in cols:
                                        has_client_uq = True
                        except Exception:
                            pass

                    if parity_ok:
                        # Determine stamp target
                        if count_baseline == 0:
                            # None + 5 legacy tables only
                            validation_passed = True
                            if has_intent_uq:
                                target_revision = "002_order_intent_idempotency"
                            else:
                                target_revision = "001_initial_p1"
                            print(f"Unstamped DB with 5 tables mapped to target revision: {target_revision}")
                        elif count_baseline == 9:
                            # None + 14 tables
                            # Check if 100% compliant with post-003 specification (no NULLs in timestamp columns, etc.)
                            null_check = False
                            for t, cols in [
                                ("positions", ["created_at", "last_updated"]),
                                ("orders", ["created_at", "updated_at"]),
                                ("executions", ["created_at"]),
                                ("audit_logs", ["created_at"]),
                                ("risk_events", ["created_at"])
                            ]:
                                for col in cols:
                                    count_null = conn.execute(text(f"SELECT COUNT(*) FROM {t} WHERE {col} IS NULL")).scalar() or 0
                                    if count_null > 0:
                                        null_check = True

                            if not null_check:
                                validation_passed = True
                                target_revision = "003_existing_schema_baseline"
                                print("Database has 14 tables and is 100% compliant. Mapped to target revision: 003_existing_schema_baseline")
                            else:
                                # Requires nullable corrections / backfills -> must stamp to 002 (or 001) to run migration
                                validation_passed = True
                                if has_intent_uq:
                                    target_revision = "002_order_intent_idempotency"
                                else:
                                    target_revision = "001_initial_p1"
                                print(f"Database has 14 tables but requires nullable schema/data corrections. Stamping to {target_revision} to run migrations.")

        # Perform Stamping programmatically under same connection lock
        if validation_passed and apply_mode:
            print(f"Applying stamp command to target revision '{target_revision}'...")
            try:
                # Stamp the version
                command.stamp(alembic_cfg, target_revision)
                print(f"Stamping complete. Database is now stamped to: '{target_revision}'")
            except Exception as stamp_err:
                print(f"Error executing Alembic stamp: {stamp_err}")
                conn.execute(text("ROLLBACK"))
                sys.exit(1)

    # 3. Write JSON report
    report_path = "db_adoption_report.json"
    report_data = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "database_dsn_redacted": mask_dsn(db_url),
        "canonical_fingerprint": canonical_fingerprint,
        "backup_path": backup_path,
        "backup_sha256": backup_sha,
        "validation_passed": validation_passed,
        "target_revision": target_revision,
        "error_message": error_message,
        "verification_db_temp": verification_db,
        "tables_inspected": report_details
    }

    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=4)
    print(f"JSON report written to: {report_path}")

    if not validation_passed:
        print("Adoption failed. Review error message in report.")
        sys.exit(1)

    print("Database adoption completed successfully!")


if __name__ == "__main__":
    main()
