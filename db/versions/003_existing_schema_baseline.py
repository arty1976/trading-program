"""existing schema baseline

Revision ID: 003_existing_schema_baseline
Revises: 002_order_intent_idempotency
Create Date: 2026-06-15 12:00:00.000000

"""
from typing import Sequence, Union, Dict, Any, List
from alembic import op
import sqlalchemy as sa
from sqlalchemy.engine.reflection import Inspector

# revision identifiers, used by Alembic.
revision: str = '003_existing_schema_baseline'
down_revision: Union[str, None] = '002_order_intent_idempotency'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
import sys
from pathlib import Path
_db_dir = Path(__file__).resolve().parents[1]
if str(_db_dir) not in sys.path:
    sys.path.insert(0, str(_db_dir))
from migration_metadata.metadata_003 import (
    BASELINE_TABLE_NAMES,
    LEGACY_TABLE_NAMES,
    TARGET_TABLE_NAMES,
    legacy_metadata,
    target_metadata,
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

def verify_diff_allowlist(diffs):
    flat_diffs = flatten_diffs(diffs)
    for d in flat_diffs:
        norm = normalize_diff(d)
        if norm[1] == "alembic_version":
            continue
        if norm not in ALLOWED_DIFFS:
            raise RuntimeError(f"Database schema parity check failed. Mismatch detected. Unallowed difference: {d} (normalized: {norm})")

def verify_primary_keys(inspector: Inspector, table_names) -> None:
    for table_name in table_names:
        pk_info = inspector.get_pk_constraint(table_name)
        pk_cols = pk_info.get("constrained_columns", [])
        if pk_cols != ["id"]:
            raise RuntimeError(f"Primary key mismatch on table '{table_name}': expected ['id'], got {pk_cols}")

def verify_uniqueness(connection) -> None:
    # positions.symbol
    dup_pos = connection.execute(sa.text("SELECT symbol, COUNT(*) FROM positions GROUP BY symbol HAVING COUNT(*) > 1")).fetchall()
    if dup_pos:
        raise RuntimeError(f"Duplicate symbol detected in positions table: {dup_pos}")
    # orders.client_order_id
    dup_orders_client = connection.execute(sa.text("SELECT client_order_id, COUNT(*) FROM orders GROUP BY client_order_id HAVING COUNT(*) > 1")).fetchall()
    if dup_orders_client:
        raise RuntimeError(f"Duplicate client_order_id detected in orders table: {dup_orders_client}")
    # orders.order_intent_id
    dup_orders_intent = connection.execute(sa.text("SELECT order_intent_id, COUNT(*) FROM orders GROUP BY order_intent_id HAVING COUNT(*) > 1")).fetchall()
    if dup_orders_intent:
        raise RuntimeError(f"Duplicate order_intent_id detected in orders table: {dup_orders_intent}")
    # executions.execution_id
    dup_exec = connection.execute(sa.text("SELECT execution_id, COUNT(*) FROM executions GROUP BY execution_id HAVING COUNT(*) > 1")).fetchall()
    if dup_exec:
        raise RuntimeError(f"Duplicate execution_id detected in executions table: {dup_exec}")

def verify_timestamp_resolution(connection) -> None:
    # Check unresolved positions
    unresolved_pos = connection.execute(sa.text("""
        SELECT COUNT(*) FROM positions
        WHERE (created_at IS NULL OR last_updated IS NULL)
          AND symbol NOT IN (SELECT DISTINCT symbol FROM executions)
    """)).scalar() or 0
    if unresolved_pos > 0:
        raise RuntimeError(f"Positions contain NULL timestamps that could not be resolved from executions. Aborting for manual recovery.")

    # Check unresolved orders
    unresolved_orders = connection.execute(sa.text("""
        SELECT COUNT(*) FROM orders
        WHERE (created_at IS NULL OR updated_at IS NULL)
          AND client_order_id NOT IN (SELECT DISTINCT entity_id FROM audit_logs)
          AND order_intent_id NOT IN (SELECT DISTINCT entity_id FROM audit_logs)
    """)).scalar() or 0
    if unresolved_orders > 0:
        raise RuntimeError(f"Orders contain NULL timestamps that could not be resolved from audit_logs. Aborting for manual recovery.")


def upgrade() -> None:
    connection = op.get_bind()
    inspector = Inspector.from_engine(connection)

    # Count how many of the 9 baseline tables currently exist
    existing_tables = set(inspector.get_table_names())
    baseline_keys = set(BASELINE_TABLE_NAMES)
    legacy_keys = set(LEGACY_TABLE_NAMES)
    existing_baseline_tables = existing_tables.intersection(baseline_keys)
    count = len(existing_baseline_tables)

    # Run validation-first sequence
    if count > 0 and count < 9:
        raise RuntimeError(f"Partial database state detected: {list(existing_baseline_tables)} exist, but other baseline tables are missing. Aborting.")

    missing_legacy = legacy_keys - existing_tables
    if missing_legacy:
        raise RuntimeError(
            f"Legacy tables are missing: {sorted(missing_legacy)}. Aborting before migration writes."
        )

    context = MigrationContext.configure(connection)
    if count == len(BASELINE_TABLE_NAMES):
        comparison_metadata = target_metadata
        pk_tables = TARGET_TABLE_NAMES
    else:
        comparison_metadata = legacy_metadata
        pk_tables = LEGACY_TABLE_NAMES

    diffs = compare_metadata(context, comparison_metadata)
    verify_diff_allowlist(diffs)
    verify_primary_keys(inspector, pk_tables)

    # All checks below are read-only and must complete before the first DML/DDL.
    verify_uniqueness(connection)
    verify_timestamp_resolution(connection)


    if "positions" in existing_tables:
        # Coalesce created_at and last_updated with min(executions.executed_at)
        connection.execute(sa.text("""
            UPDATE positions
            SET created_at = (
                SELECT MIN(executed_at) FROM executions WHERE executions.symbol = positions.symbol
            )
            WHERE created_at IS NULL
        """))
        connection.execute(sa.text("""
            UPDATE positions
            SET last_updated = (
                SELECT MIN(executed_at) FROM executions WHERE executions.symbol = positions.symbol
            )
            WHERE last_updated IS NULL
        """))
        # Verify if any NULLs remain. If they do, we cannot backfill them safely -> abort
        null_check = connection.execute(sa.text("SELECT COUNT(*) FROM positions WHERE created_at IS NULL OR last_updated IS NULL")).scalar()
        if null_check > 0:
            raise RuntimeError("Positions contain NULL timestamps that could not be resolved from executions. Aborting for manual recovery.")

    if "orders" in existing_tables:
        # Coalesce created_at and updated_at with audit_logs.timestamp
        connection.execute(sa.text("""
            UPDATE orders
            SET created_at = (
                SELECT MIN(timestamp) FROM audit_logs
                WHERE audit_logs.entity_id = orders.client_order_id OR audit_logs.entity_id = orders.order_intent_id
            )
            WHERE created_at IS NULL
        """))
        connection.execute(sa.text("""
            UPDATE orders
            SET updated_at = (
                SELECT MIN(timestamp) FROM audit_logs
                WHERE audit_logs.entity_id = orders.client_order_id OR audit_logs.entity_id = orders.order_intent_id
            )
            WHERE updated_at IS NULL
        """))
        null_check = connection.execute(sa.text("SELECT COUNT(*) FROM orders WHERE created_at IS NULL OR updated_at IS NULL")).scalar()
        if null_check > 0:
            raise RuntimeError("Orders contain NULL timestamps that could not be resolved from audit_logs. Aborting for manual recovery.")

    if "executions" in existing_tables:
        connection.execute(sa.text("UPDATE executions SET created_at = executed_at WHERE created_at IS NULL"))
        null_check = connection.execute(sa.text("SELECT COUNT(*) FROM executions WHERE created_at IS NULL")).scalar()
        if null_check > 0:
            raise RuntimeError("Executions contain NULL timestamps that could not be resolved. Aborting.")

    if "audit_logs" in existing_tables:
        connection.execute(sa.text("UPDATE audit_logs SET created_at = timestamp WHERE created_at IS NULL"))
        null_check = connection.execute(sa.text("SELECT COUNT(*) FROM audit_logs WHERE created_at IS NULL")).scalar()
        if null_check > 0:
            raise RuntimeError("Audit logs contain NULL timestamps that could not be resolved. Aborting.")

    if "risk_events" in existing_tables:
        connection.execute(sa.text("UPDATE risk_events SET created_at = timestamp WHERE created_at IS NULL"))
        null_check = connection.execute(sa.text("SELECT COUNT(*) FROM risk_events WHERE created_at IS NULL")).scalar()
        if null_check > 0:
            raise RuntimeError("Risk events contain NULL timestamps that could not be resolved. Aborting.")

    # Check if constraints/indexes exist to avoid ValueError on SQLite databases created via create_all()
    uq_positions_exists = False
    ix_positions_exists = False
    if "positions" in existing_tables:
        uq_constraints = inspector.get_unique_constraints("positions")
        for uq in uq_constraints:
            if uq.get("name") == "uq_positions_symbol":
                uq_positions_exists = True
                break
        indexes = inspector.get_indexes("positions")
        for idx in indexes:
            if idx.get("name") == "ix_positions_symbol":
                ix_positions_exists = True
                break

    uq_orders_exists = False
    ix_orders_exists = False
    if "orders" in existing_tables:
        uq_constraints = inspector.get_unique_constraints("orders")
        for uq in uq_constraints:
            if uq.get("name") == "uq_orders_order_intent_id":
                uq_orders_exists = True
                break
        indexes = inspector.get_indexes("orders")
        for idx in indexes:
            if idx.get("name") == "ix_orders_order_intent_id":
                ix_orders_exists = True
                break

    # Alter columns to nullable=False on legacy tables
    with op.batch_alter_table("positions") as batch_op:
        if uq_positions_exists:
            batch_op.drop_constraint("uq_positions_symbol", type_="unique")
        if ix_positions_exists:
            batch_op.drop_index("ix_positions_symbol")
        batch_op.alter_column("created_at", nullable=False, type_=sa.DateTime(timezone=True))
        batch_op.alter_column("last_updated", nullable=False, type_=sa.DateTime(timezone=True))
        batch_op.create_index("ix_positions_symbol", ["symbol"], unique=True)

    with op.batch_alter_table("orders") as batch_op:
        if uq_orders_exists:
            batch_op.drop_constraint("uq_orders_order_intent_id", type_="unique")
        if ix_orders_exists:
            batch_op.drop_index("ix_orders_order_intent_id")
        batch_op.alter_column("created_at", nullable=False, type_=sa.DateTime(timezone=True))
        batch_op.alter_column("updated_at", nullable=False, type_=sa.DateTime(timezone=True))
        batch_op.create_index("ix_orders_order_intent_id", ["order_intent_id"], unique=True)

    with op.batch_alter_table("executions") as batch_op:
        batch_op.alter_column("created_at", nullable=False, type_=sa.DateTime(timezone=True))

    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column("created_at", nullable=False, type_=sa.DateTime(timezone=True))

    with op.batch_alter_table("risk_events") as batch_op:
        batch_op.alter_column("created_at", nullable=False, type_=sa.DateTime(timezone=True))

    # Create the 9 missing baseline tables if count was 0
    if count == 0:
        op.create_table(
            "market_daily_prices",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("open_price", sa.Numeric(precision=15, scale=4), nullable=False),
            sa.Column("high_price", sa.Numeric(precision=15, scale=4), nullable=False),
            sa.Column("low_price", sa.Numeric(precision=15, scale=4), nullable=False),
            sa.Column("close_price", sa.Numeric(precision=15, scale=4), nullable=False),
            sa.Column("volume", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_market_daily_prices")
        )
        op.create_index("ix_market_daily_prices_symbol", "market_daily_prices", ["symbol"], unique=False)
        op.create_index("ix_market_daily_prices_trade_date", "market_daily_prices", ["trade_date"], unique=False)

        op.create_table(
            "listed_stock_history",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("company_name", sa.String(length=100), nullable=False),
            sa.Column("market_type", sa.String(length=20), nullable=False),
            sa.Column("listing_date", sa.Date(), nullable=False),
            sa.Column("delisting_date", sa.Date(), nullable=True),
            sa.Column("is_suspended", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_listed_stock_history")
        )
        op.create_index("ix_listed_stock_history_symbol", "listed_stock_history", ["symbol"], unique=False)

        op.create_table(
            "stock_factors",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("calc_date", sa.Date(), nullable=False),
            sa.Column("momentum_score", sa.Numeric(precision=10, scale=4), nullable=True),
            sa.Column("value_score", sa.Numeric(precision=10, scale=4), nullable=True),
            sa.Column("quality_score", sa.Numeric(precision=10, scale=4), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_stock_factors")
        )
        op.create_index("ix_stock_factors_symbol", "stock_factors", ["symbol"], unique=False)
        op.create_index("ix_stock_factors_calc_date", "stock_factors", ["calc_date"], unique=False)

        op.create_table(
            "stock_futures_daily",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("close_price", sa.Numeric(precision=15, scale=4), nullable=False),
            sa.Column("open_interest", sa.Integer(), nullable=False),
            sa.Column("volume", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_stock_futures_daily")
        )
        op.create_index("ix_stock_futures_daily_symbol", "stock_futures_daily", ["symbol"], unique=False)
        op.create_index("ix_stock_futures_daily_trade_date", "stock_futures_daily", ["trade_date"], unique=False)

        op.create_table(
            "index_futures_daily",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("close_price", sa.Numeric(precision=15, scale=4), nullable=False),
            sa.Column("open_interest", sa.Integer(), nullable=False),
            sa.Column("volume", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_index_futures_daily")
        )
        op.create_index("ix_index_futures_daily_symbol", "index_futures_daily", ["symbol"], unique=False)
        op.create_index("ix_index_futures_daily_trade_date", "index_futures_daily", ["trade_date"], unique=False)

        op.create_table(
            "market_regime",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("regime_date", sa.Date(), nullable=False),
            sa.Column("state", sa.String(length=20), nullable=False),
            sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_market_regime")
        )
        op.create_index("ix_market_regime_regime_date", "market_regime", ["regime_date"], unique=False)

        op.create_table(
            "portfolio_snapshots",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("snapshot_date", sa.DateTime(timezone=True), nullable=False),
            sa.Column("total_asset", sa.Numeric(precision=20, scale=4), nullable=False),
            sa.Column("cash_balance", sa.Numeric(precision=20, scale=4), nullable=False),
            sa.Column("stock_value", sa.Numeric(precision=20, scale=4), nullable=False),
            sa.Column("cash_ratio", sa.Numeric(precision=5, scale=4), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_portfolio_snapshots")
        )
        op.create_index("ix_portfolio_snapshots_snapshot_date", "portfolio_snapshots", ["snapshot_date"], unique=False)

        op.create_table(
            "ai_decisions",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("decision_id", sa.String(length=50), nullable=False),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("decision_type", sa.String(length=20), nullable=False),
            sa.Column("raw_response", sa.JSON(), nullable=False),
            sa.Column("validator_status", sa.String(length=20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_ai_decisions"),
            sa.UniqueConstraint("decision_id", name="uq_ai_decisions_decision_id")
        )
        op.create_index("ix_ai_decisions_symbol", "ai_decisions", ["symbol"], unique=False)

        op.create_table(
            "system_health",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
            sa.Column("process_status", sa.String(length=20), nullable=False),
            sa.Column("db_status", sa.String(length=20), nullable=False),
            sa.Column("api_status", sa.String(length=20), nullable=False),
            sa.Column("details", sa.JSON(), nullable=True),
            sa.PrimaryKeyConstraint("id", name="pk_system_health")
        )


def downgrade() -> None:
    # 1. Drop the 9 baseline tables in reverse foreign key order
    op.drop_table("system_health")

    op.drop_index("ix_ai_decisions_symbol", table_name="ai_decisions")
    op.drop_table("ai_decisions")

    op.drop_index("ix_portfolio_snapshots_snapshot_date", table_name="portfolio_snapshots")
    op.drop_table("portfolio_snapshots")

    op.drop_index("ix_market_regime_regime_date", table_name="market_regime")
    op.drop_table("market_regime")

    op.drop_index("ix_index_futures_daily_trade_date", table_name="index_futures_daily")
    op.drop_index("ix_index_futures_daily_symbol", table_name="index_futures_daily")
    op.drop_table("index_futures_daily")

    op.drop_index("ix_stock_futures_daily_trade_date", table_name="stock_futures_daily")
    op.drop_index("ix_stock_futures_daily_symbol", table_name="stock_futures_daily")
    op.drop_table("stock_futures_daily")

    op.drop_index("ix_stock_factors_calc_date", table_name="stock_factors")
    op.drop_index("ix_stock_factors_symbol", table_name="stock_factors")
    op.drop_table("stock_factors")

    op.drop_index("ix_listed_stock_history_symbol", table_name="listed_stock_history")
    op.drop_table("listed_stock_history")

    op.drop_index("ix_market_daily_prices_trade_date", table_name="market_daily_prices")
    op.drop_index("ix_market_daily_prices_symbol", table_name="market_daily_prices")
    op.drop_table("market_daily_prices")

    # 2. Revert the non-nullable timestamp columns back to nullable on the 5 legacy tables
    with op.batch_alter_table("positions") as batch_op:
        batch_op.drop_index("ix_positions_symbol")
        batch_op.alter_column("created_at", nullable=True, type_=sa.DateTime(timezone=True))
        batch_op.alter_column("last_updated", nullable=True, type_=sa.DateTime(timezone=True))
        batch_op.create_unique_constraint("uq_positions_symbol", ["symbol"])
        batch_op.create_index("ix_positions_symbol", ["symbol"], unique=False)

    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_index("ix_orders_order_intent_id")
        batch_op.alter_column("created_at", nullable=True, type_=sa.DateTime(timezone=True))
        batch_op.alter_column("updated_at", nullable=True, type_=sa.DateTime(timezone=True))
        batch_op.create_unique_constraint("uq_orders_order_intent_id", ["order_intent_id"])
        batch_op.create_index("ix_orders_order_intent_id", ["order_intent_id"], unique=False)

    with op.batch_alter_table("executions") as batch_op:
        batch_op.alter_column("created_at", nullable=True, type_=sa.DateTime(timezone=True))

    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column("created_at", nullable=True, type_=sa.DateTime(timezone=True))

    with op.batch_alter_table("risk_events") as batch_op:
        batch_op.alter_column("created_at", nullable=True, type_=sa.DateTime(timezone=True))
