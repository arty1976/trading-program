"""Create durable append-only paper trading ledger tables.

Revision ID: 010_paper_trading_ledger
Revises: 009_database_restore_events
Create Date: 2026-06-29 17:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "010_paper_trading_ledger"
down_revision: Union[str, None] = "009_database_restore_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "paper_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_session_id", sa.String(length=100), nullable=False),
        sa.Column("ledger_id", sa.String(length=100), nullable=False),
        sa.Column("schema_version", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("ledger_header", sa.JSON(), nullable=False),
        sa.Column("pnl_payload", sa.JSON(), nullable=False),
        sa.Column("ledger_output_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("pnl_output_fingerprint", sa.String(length=64), nullable=False),
        sa.Column(
            "reconciliation_output_fingerprint",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("session_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("persisted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_paper_sessions_paper_sessions_network_calls_zero"),
        ),
        sa.CheckConstraint(
            "oms_submit_attempted = false",
            name=op.f("ck_paper_sessions_paper_sessions_oms_submit_false"),
        ),
        sa.CheckConstraint(
            "status = 'PERSISTED'",
            name=op.f("ck_paper_sessions_paper_sessions_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_sessions")),
    )
    op.create_index(
        "ix_paper_sessions_as_of_date",
        "paper_sessions",
        ["as_of_date"],
        unique=False,
    )
    op.create_index(
        "ix_paper_sessions_as_of_persisted",
        "paper_sessions",
        ["as_of_date", "persisted_at"],
        unique=False,
    )
    op.create_index(
        "ix_paper_sessions_ledger_id",
        "paper_sessions",
        ["ledger_id"],
        unique=True,
    )
    op.create_index(
        "ix_paper_sessions_paper_session_id",
        "paper_sessions",
        ["paper_session_id"],
        unique=True,
    )
    op.create_index(
        "ix_paper_sessions_persisted_at",
        "paper_sessions",
        ["persisted_at"],
        unique=False,
    )

    op.create_table(
        "paper_orders",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_session_id", sa.String(length=100), nullable=False),
        sa.Column("paper_order_id", sa.String(length=100), nullable=False),
        sa.Column("event_sequence", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("requested_quantity", sa.Integer(), nullable=False),
        sa.Column("filled_quantity", sa.Integer(), nullable=False),
        sa.Column("remaining_quantity", sa.Integer(), nullable=False),
        sa.Column("record_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("order_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event_sequence > 0",
            name=op.f("ck_paper_orders_paper_orders_event_sequence_positive"),
        ),
        sa.CheckConstraint(
            "filled_quantity >= 0 AND remaining_quantity >= 0",
            name=op.f("ck_paper_orders_paper_orders_quantities_nonnegative"),
        ),
        sa.CheckConstraint(
            "requested_quantity > 0",
            name=op.f("ck_paper_orders_paper_orders_requested_quantity_positive"),
        ),
        sa.CheckConstraint(
            "status IN ('CREATED', 'ACTIVE', 'PARTIALLY_FILLED', 'FILLED', "
            "'CANCELLED', 'EXPIRED')",
            name=op.f("ck_paper_orders_paper_orders_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_session_id"],
            ["paper_sessions.paper_session_id"],
            name=op.f("fk_paper_orders_paper_session_id_paper_sessions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_orders")),
        sa.UniqueConstraint(
            "paper_session_id",
            "event_sequence",
            name="uq_paper_orders_session_event_sequence",
        ),
    )
    op.create_index(
        "ix_paper_orders_paper_order_id",
        "paper_orders",
        ["paper_order_id"],
        unique=True,
    )
    op.create_index(
        "ix_paper_orders_paper_session_id",
        "paper_orders",
        ["paper_session_id"],
        unique=False,
    )
    op.create_index(
        "ix_paper_orders_session_symbol",
        "paper_orders",
        ["paper_session_id", "symbol"],
        unique=False,
    )
    op.create_index("ix_paper_orders_status", "paper_orders", ["status"], unique=False)
    op.create_index("ix_paper_orders_symbol", "paper_orders", ["symbol"], unique=False)

    op.create_table(
        "simulated_fills",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_session_id", sa.String(length=100), nullable=False),
        sa.Column("simulated_fill_id", sa.String(length=100), nullable=False),
        sa.Column("paper_order_id", sa.String(length=100), nullable=False),
        sa.Column("event_sequence", sa.Integer(), nullable=False),
        sa.Column("fill_sequence", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("record_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("fill_payload", sa.JSON(), nullable=False),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "quantity > 0",
            name=op.f("ck_simulated_fills_simulated_fills_quantity_positive"),
        ),
        sa.CheckConstraint(
            "event_sequence > 0 AND fill_sequence > 0",
            name=op.f("ck_simulated_fills_simulated_fills_sequences_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_order_id"],
            ["paper_orders.paper_order_id"],
            name=op.f("fk_simulated_fills_paper_order_id_paper_orders"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["paper_session_id"],
            ["paper_sessions.paper_session_id"],
            name=op.f("fk_simulated_fills_paper_session_id_paper_sessions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulated_fills")),
        sa.UniqueConstraint(
            "paper_session_id",
            "event_sequence",
            name="uq_simulated_fills_session_event_sequence",
        ),
        sa.UniqueConstraint(
            "paper_session_id",
            "paper_order_id",
            "fill_sequence",
            name="uq_simulated_fills_session_order_sequence",
        ),
    )
    op.create_index(
        "ix_simulated_fills_filled_at",
        "simulated_fills",
        ["filled_at"],
        unique=False,
    )
    op.create_index(
        "ix_simulated_fills_paper_order_id",
        "simulated_fills",
        ["paper_order_id"],
        unique=False,
    )
    op.create_index(
        "ix_simulated_fills_paper_session_id",
        "simulated_fills",
        ["paper_session_id"],
        unique=False,
    )
    op.create_index(
        "ix_simulated_fills_session_filled_at",
        "simulated_fills",
        ["paper_session_id", "filled_at"],
        unique=False,
    )
    op.create_index(
        "ix_simulated_fills_simulated_fill_id",
        "simulated_fills",
        ["simulated_fill_id"],
        unique=True,
    )
    op.create_index(
        "ix_simulated_fills_symbol",
        "simulated_fills",
        ["symbol"],
        unique=False,
    )

    op.create_table(
        "paper_cash_ledger",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_session_id", sa.String(length=100), nullable=False),
        sa.Column("event_sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("simulated_fill_id", sa.String(length=100), nullable=True),
        sa.Column("delta_krw", sa.Numeric(precision=30, scale=8), nullable=False),
        sa.Column("balance_krw", sa.Numeric(precision=30, scale=8), nullable=False),
        sa.Column("record_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "balance_krw >= 0",
            name=op.f("ck_paper_cash_ledger_paper_cash_ledger_balance_nonnegative"),
        ),
        sa.CheckConstraint(
            "event_sequence >= 0",
            name=op.f("ck_paper_cash_ledger_paper_cash_ledger_event_sequence_nonnegative"),
        ),
        sa.CheckConstraint(
            "event_type IN ('OPENING', 'FILL')",
            name=op.f("ck_paper_cash_ledger_paper_cash_ledger_event_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_session_id"],
            ["paper_sessions.paper_session_id"],
            name=op.f("fk_paper_cash_ledger_paper_session_id_paper_sessions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["simulated_fill_id"],
            ["simulated_fills.simulated_fill_id"],
            name=op.f("fk_paper_cash_ledger_simulated_fill_id_simulated_fills"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_cash_ledger")),
        sa.UniqueConstraint(
            "paper_session_id",
            "event_sequence",
            name="uq_paper_cash_ledger_session_event_sequence",
        ),
    )
    op.create_index(
        "ix_paper_cash_ledger_paper_session_id",
        "paper_cash_ledger",
        ["paper_session_id"],
        unique=False,
    )
    op.create_index(
        "ix_paper_cash_ledger_simulated_fill_id",
        "paper_cash_ledger",
        ["simulated_fill_id"],
        unique=True,
    )

    op.create_table(
        "paper_position_ledger",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_session_id", sa.String(length=100), nullable=False),
        sa.Column("snapshot_stage", sa.String(length=20), nullable=False),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("average_cost_krw", sa.Numeric(precision=30, scale=8), nullable=False),
        sa.Column("mark_price_krw", sa.Numeric(precision=30, scale=8), nullable=False),
        sa.Column("market_value_krw", sa.Numeric(precision=30, scale=8), nullable=False),
        sa.Column("record_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("position_payload", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "average_cost_krw >= 0 AND mark_price_krw >= 0 "
            "AND market_value_krw >= 0",
            name=op.f("ck_paper_position_ledger_paper_position_ledger_values_nonnegative"),
        ),
        sa.CheckConstraint(
            "quantity >= 0",
            name=op.f("ck_paper_position_ledger_paper_position_ledger_quantity_nonnegative"),
        ),
        sa.CheckConstraint(
            "snapshot_stage IN ('OPENING', 'FINAL')",
            name=op.f("ck_paper_position_ledger_paper_position_ledger_stage_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_session_id"],
            ["paper_sessions.paper_session_id"],
            name=op.f("fk_paper_position_ledger_paper_session_id_paper_sessions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_position_ledger")),
        sa.UniqueConstraint(
            "paper_session_id",
            "snapshot_stage",
            "symbol",
            name="uq_paper_position_ledger_session_stage_symbol",
        ),
    )
    op.create_index(
        "ix_paper_position_ledger_paper_session_id",
        "paper_position_ledger",
        ["paper_session_id"],
        unique=False,
    )
    op.create_index(
        "ix_paper_position_ledger_session_stage",
        "paper_position_ledger",
        ["paper_session_id", "snapshot_stage"],
        unique=False,
    )
    op.create_index(
        "ix_paper_position_ledger_symbol",
        "paper_position_ledger",
        ["symbol"],
        unique=False,
    )

    op.create_table(
        "paper_reconciliation_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_session_id", sa.String(length=100), nullable=False),
        sa.Column("reconciliation_id", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("invariant_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("output_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("result_payload", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("persisted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f(
                "ck_paper_reconciliation_runs_paper_reconciliation_runs_network_calls_zero"
            ),
        ),
        sa.CheckConstraint(
            "oms_submit_attempted = false",
            name=op.f(
                "ck_paper_reconciliation_runs_paper_reconciliation_runs_oms_submit_false"
            ),
        ),
        sa.CheckConstraint(
            "status = 'PASS'",
            name=op.f("ck_paper_reconciliation_runs_paper_reconciliation_runs_status_pass"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_session_id"],
            ["paper_sessions.paper_session_id"],
            name=op.f(
                "fk_paper_reconciliation_runs_paper_session_id_paper_sessions"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_reconciliation_runs")),
    )
    op.create_index(
        "ix_paper_reconciliation_runs_paper_session_id",
        "paper_reconciliation_runs",
        ["paper_session_id"],
        unique=False,
    )
    op.create_index(
        "ix_paper_reconciliation_runs_reconciliation_id",
        "paper_reconciliation_runs",
        ["reconciliation_id"],
        unique=True,
    )
    op.create_index(
        "ix_paper_reconciliation_runs_session_created",
        "paper_reconciliation_runs",
        ["paper_session_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_paper_reconciliation_runs_status",
        "paper_reconciliation_runs",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("paper_reconciliation_runs")
    op.drop_table("paper_position_ledger")
    op.drop_table("paper_cash_ledger")
    op.drop_table("simulated_fills")
    op.drop_table("paper_orders")
    op.drop_table("paper_sessions")
