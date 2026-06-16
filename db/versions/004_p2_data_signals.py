"""P2 data and signal schema

Revision ID: 004_p2_data_signals
Revises: 003_existing_schema_baseline
Create Date: 2026-06-15 23:45:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "004_p2_data_signals"
down_revision: Union[str, None] = "003_existing_schema_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _reject_duplicate_rows(table: str, columns: tuple[str, ...]) -> None:
    column_list = ", ".join(columns)
    duplicate = op.get_bind().execute(
        sa.text(
            f"SELECT {column_list}, COUNT(*) AS row_count "
            f"FROM {table} GROUP BY {column_list} HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            f"Cannot add the P2 conflict key to {table}: duplicate row {tuple(duplicate)}"
        )


def upgrade() -> None:
    _reject_duplicate_rows("market_daily_prices", ("symbol", "trade_date"))
    _reject_duplicate_rows("stock_futures_daily", ("symbol", "trade_date"))
    _reject_duplicate_rows("index_futures_daily", ("symbol", "trade_date"))

    op.create_table(
        "collection_manifests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collection_manifests")),
        sa.UniqueConstraint(
            "source",
            "target_date",
            "snapshot_id",
            name="uq_collection_manifests_source_target_snapshot",
        ),
    )
    op.create_index(
        "ix_collection_manifests_snapshot_id",
        "collection_manifests",
        ["snapshot_id"],
        unique=False,
    )
    op.create_index(
        "ix_collection_manifests_status_target_date",
        "collection_manifests",
        ["status", "target_date"],
        unique=False,
    )

    op.create_table(
        "market_raw_data",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("manifest_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["manifest_id"],
            ["collection_manifests.id"],
            name=op.f("fk_market_raw_data_manifest_id_collection_manifests"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_raw_data")),
        sa.UniqueConstraint(
            "symbol", "trade_date", "source", name="uq_market_raw_data_natural_key"
        ),
    )
    op.create_index("ix_market_raw_data_symbol", "market_raw_data", ["symbol"])
    op.create_index("ix_market_raw_data_trade_date", "market_raw_data", ["trade_date"])
    op.create_index(
        "ix_market_raw_data_source_trade_date",
        "market_raw_data",
        ["source", "trade_date"],
    )

    op.create_table(
        "corporate_actions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("effective_at", sa.Date(), nullable=False),
        sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("adjustment_factor", sa.Numeric(20, 10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_corporate_actions")),
        sa.UniqueConstraint(
            "symbol",
            "event_type",
            "effective_at",
            "version",
            name="uq_corporate_actions_natural_key",
        ),
    )
    op.create_index("ix_corporate_actions_symbol", "corporate_actions", ["symbol"])
    op.create_index(
        "ix_corporate_actions_symbol_known_at",
        "corporate_actions",
        ["symbol", "known_at"],
    )

    op.create_table(
        "corporate_disclosures",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("announcement_id", sa.String(length=100), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("disclosure_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("announcement_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_corporate_disclosures")),
        sa.UniqueConstraint(
            "source",
            "announcement_id",
            "version",
            name="uq_corporate_disclosures_natural_key",
        ),
    )
    op.create_index("ix_corporate_disclosures_symbol", "corporate_disclosures", ["symbol"])
    op.create_index(
        "ix_corporate_disclosures_symbol_known_at",
        "corporate_disclosures",
        ["symbol", "known_at"],
    )

    op.create_table(
        "disclosure_corrections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("original_disclosure_id", sa.Integer(), nullable=False),
        sa.Column("corrected_disclosure_id", sa.Integer(), nullable=False),
        sa.Column("corrected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["original_disclosure_id"],
            ["corporate_disclosures.id"],
            name=op.f(
                "fk_disclosure_corrections_original_disclosure_id_corporate_disclosures"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["corrected_disclosure_id"],
            ["corporate_disclosures.id"],
            name=op.f(
                "fk_disclosure_corrections_corrected_disclosure_id_corporate_disclosures"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_disclosure_corrections")),
        sa.UniqueConstraint(
            "original_disclosure_id",
            "corrected_disclosure_id",
            name="uq_disclosure_corrections_pair",
        ),
    )

    op.create_table(
        "financial_reports",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("quarter", sa.Integer(), nullable=False),
        sa.Column("report_type", sa.String(length=40), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_reports")),
        sa.UniqueConstraint(
            "symbol",
            "year",
            "quarter",
            "report_type",
            "version",
            name="uq_financial_reports_natural_key",
        ),
    )
    op.create_index("ix_financial_reports_symbol", "financial_reports", ["symbol"])
    op.create_index(
        "ix_financial_reports_symbol_known_at",
        "financial_reports",
        ["symbol", "known_at"],
    )

    op.create_table(
        "financial_facts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("account_name", sa.String(length=200), nullable=False),
        sa.Column("amount", sa.Numeric(24, 4), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["financial_reports.id"],
            name=op.f("fk_financial_facts_report_id_financial_reports"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_facts")),
        sa.UniqueConstraint(
            "report_id",
            "account_name",
            "period_end",
            name="uq_financial_facts_report_account_period",
        ),
    )
    op.create_index("ix_financial_facts_report_id", "financial_facts", ["report_id"])

    op.create_table(
        "stock_status_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_status_events")),
        sa.UniqueConstraint(
            "symbol",
            "event_type",
            "start_date",
            "known_at",
            name="uq_stock_status_events_natural_key",
        ),
    )
    op.create_index("ix_stock_status_events_symbol", "stock_status_events", ["symbol"])
    op.create_index(
        "ix_stock_status_events_symbol_dates",
        "stock_status_events",
        ["symbol", "start_date", "end_date"],
    )

    op.create_table(
        "factor_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("strategy_version", sa.String(length=64), nullable=False),
        sa.Column("lineage", sa.JSON(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_factor_snapshots")),
        sa.UniqueConstraint("snapshot_id", name="uq_factor_snapshots_snapshot_id"),
    )
    op.create_index(
        "ix_factor_snapshots_trade_strategy",
        "factor_snapshots",
        ["trade_date", "strategy_version"],
    )

    with op.batch_alter_table("market_daily_prices") as batch_op:
        batch_op.create_unique_constraint(
            "uq_market_daily_prices_symbol_trade_date", ["symbol", "trade_date"]
        )
    with op.batch_alter_table("stock_futures_daily") as batch_op:
        batch_op.create_unique_constraint(
            "uq_stock_futures_daily_symbol_trade_date", ["symbol", "trade_date"]
        )
    with op.batch_alter_table("index_futures_daily") as batch_op:
        batch_op.create_unique_constraint(
            "uq_index_futures_daily_symbol_trade_date", ["symbol", "trade_date"]
        )
    with op.batch_alter_table("stock_factors") as batch_op:
        batch_op.add_column(sa.Column("snapshot_id", sa.String(length=64), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_stock_factors_snapshot_id_factor_snapshots"),
            "factor_snapshots",
            ["snapshot_id"],
            ["snapshot_id"],
            ondelete="CASCADE",
        )
        batch_op.create_unique_constraint(
            "uq_stock_factors_snapshot_symbol", ["snapshot_id", "symbol"]
        )
        batch_op.create_index("ix_stock_factors_snapshot_id", ["snapshot_id"])

    op.create_table(
        "active_factor_snapshot",
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("strategy_version", sa.String(length=64), nullable=False),
        sa.Column("snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["factor_snapshots.snapshot_id"],
            name=op.f("fk_active_factor_snapshot_snapshot_id_factor_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "trade_date", "strategy_version", name=op.f("pk_active_factor_snapshot")
        ),
    )

    op.create_table(
        "market_regime_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("regime_date", sa.Date(), nullable=False),
        sa.Column("strategy_version", sa.String(length=64), nullable=False),
        sa.Column("snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lineage", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_regime_snapshots")),
        sa.UniqueConstraint(
            "regime_date",
            "strategy_version",
            "snapshot_id",
            name="uq_market_regime_snapshots_natural_key",
        ),
    )
    op.create_index(
        "ix_market_regime_snapshots_date_strategy",
        "market_regime_snapshots",
        ["regime_date", "strategy_version"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_market_regime_snapshots_date_strategy",
        table_name="market_regime_snapshots",
    )
    op.drop_table("market_regime_snapshots")
    op.drop_table("active_factor_snapshot")

    with op.batch_alter_table("stock_factors") as batch_op:
        batch_op.drop_index("ix_stock_factors_snapshot_id")
        batch_op.drop_constraint("uq_stock_factors_snapshot_symbol", type_="unique")
        batch_op.drop_constraint(
            op.f("fk_stock_factors_snapshot_id_factor_snapshots"), type_="foreignkey"
        )
        batch_op.drop_column("snapshot_id")
    with op.batch_alter_table("index_futures_daily") as batch_op:
        batch_op.drop_constraint(
            "uq_index_futures_daily_symbol_trade_date", type_="unique"
        )
    with op.batch_alter_table("stock_futures_daily") as batch_op:
        batch_op.drop_constraint(
            "uq_stock_futures_daily_symbol_trade_date", type_="unique"
        )
    with op.batch_alter_table("market_daily_prices") as batch_op:
        batch_op.drop_constraint(
            "uq_market_daily_prices_symbol_trade_date", type_="unique"
        )

    op.drop_index("ix_factor_snapshots_trade_strategy", table_name="factor_snapshots")
    op.drop_table("factor_snapshots")
    op.drop_index("ix_stock_status_events_symbol_dates", table_name="stock_status_events")
    op.drop_index("ix_stock_status_events_symbol", table_name="stock_status_events")
    op.drop_table("stock_status_events")
    op.drop_index("ix_financial_facts_report_id", table_name="financial_facts")
    op.drop_table("financial_facts")
    op.drop_index("ix_financial_reports_symbol_known_at", table_name="financial_reports")
    op.drop_index("ix_financial_reports_symbol", table_name="financial_reports")
    op.drop_table("financial_reports")
    op.drop_table("disclosure_corrections")
    op.drop_index(
        "ix_corporate_disclosures_symbol_known_at", table_name="corporate_disclosures"
    )
    op.drop_index("ix_corporate_disclosures_symbol", table_name="corporate_disclosures")
    op.drop_table("corporate_disclosures")
    op.drop_index("ix_corporate_actions_symbol_known_at", table_name="corporate_actions")
    op.drop_index("ix_corporate_actions_symbol", table_name="corporate_actions")
    op.drop_table("corporate_actions")
    op.drop_index("ix_market_raw_data_source_trade_date", table_name="market_raw_data")
    op.drop_index("ix_market_raw_data_trade_date", table_name="market_raw_data")
    op.drop_index("ix_market_raw_data_symbol", table_name="market_raw_data")
    op.drop_table("market_raw_data")
    op.drop_index(
        "ix_collection_manifests_status_target_date", table_name="collection_manifests"
    )
    op.drop_index(
        "ix_collection_manifests_snapshot_id", table_name="collection_manifests"
    )
    op.drop_table("collection_manifests")
