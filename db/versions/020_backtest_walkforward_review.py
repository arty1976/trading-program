"""Create P8I backtest result and walk-forward evidence / review tables.

Revision ID: 020_backtest_walkforward_review
Revises: 019_pretrade_risk_review
Create Date: 2026-07-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "020_backtest_walkforward_review"
down_revision: Union[str, None] = "019_pretrade_risk_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _false_checks(prefix: str) -> list[sa.CheckConstraint]:
    columns = (
        ("virtual_execution_allowed", "virtual_execution_false"),
        ("order_submission_allowed", "order_submission_false"),
        ("hashkey_allowed", "hashkey_allowed_false"),
        ("signing_allowed", "signing_allowed_false"),
        ("cash_order_allowed", "cash_order_allowed_false"),
        ("oms_submit_allowed", "oms_submit_allowed_false"),
        ("submitted", "submitted_false"),
        ("order_endpoint_called", "order_endpoint_false"),
        ("signing_endpoint_called", "signing_endpoint_false"),
        ("cash_order_endpoint_called", "cash_order_endpoint_false"),
        ("oms_submit_attempted", "oms_submit_false"),
        ("live_auto_enabled", "live_auto_false"),
        ("kis_real_order_enabled", "kis_real_order_false"),
    )
    return [
        sa.CheckConstraint(f"{column} = false", name=op.f(f"ck_{prefix}_{suffix}"))
        for column, suffix in columns
    ]


def _false_columns() -> list[sa.Column]:
    names = (
        "virtual_execution_allowed",
        "order_submission_allowed",
        "hashkey_allowed",
        "signing_allowed",
        "cash_order_allowed",
        "oms_submit_allowed",
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    )
    return [sa.Column(name, sa.Boolean(), nullable=False) for name in names]


def upgrade() -> None:
    results = "kis_backtest_results"
    op.create_table(
        results,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("result_id", sa.String(64), nullable=False),
        sa.Column("backtest_id", sa.String(120), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("data_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("total_return_pct", sa.String(40), nullable=False),
        sa.Column("cagr", sa.String(40), nullable=False),
        sa.Column("sharpe", sa.String(40), nullable=False),
        sa.Column("sortino", sa.String(40), nullable=False),
        sa.Column("max_drawdown", sa.String(40), nullable=False),
        sa.Column("win_rate", sa.String(40), nullable=False),
        sa.Column("turnover", sa.String(40), nullable=False),
        sa.Column("factor_ic", sa.String(40), nullable=False),
        sa.Column("trade_count", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *_false_columns(),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('COMPLETED','FAIL')",
            name=op.f("ck_kis_backtest_results_status_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_backtest_results_network_calls_zero"),
        ),
        *_false_checks(results),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_backtest_results")),
    )
    op.create_index(op.f(f"ix_{results}_result_id"), results, ["result_id"], unique=True)
    op.create_index(op.f(f"ix_{results}_backtest_id"), results, ["backtest_id"])

    evidences = "kis_walkforward_evidences"
    op.create_table(
        evidences,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("walkforward_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("split_mode", sa.String(20), nullable=False),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("dataset_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("valid_split_count", sa.Integer(), nullable=False),
        sa.Column("mean_oos_sharpe", sa.String(40), nullable=False),
        sa.Column("oos_positive_split_ratio", sa.String(40), nullable=False),
        sa.Column("mean_sharpe_degradation_pct", sa.String(40), nullable=False),
        sa.Column("fragile_axis_count", sa.Integer(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *_false_columns(),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('ROBUST','FRAGILE','FAIL')",
            name=op.f("ck_kis_walkforward_evidences_status_valid"),
        ),
        sa.CheckConstraint(
            "split_mode IN ('ROLLING','ANCHORED')",
            name=op.f("ck_kis_walkforward_evidences_split_mode_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_walkforward_evidences_network_calls_zero"),
        ),
        *_false_checks(evidences),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_walkforward_evidences")),
    )
    op.create_index(
        op.f(f"ix_{evidences}_walkforward_id"), evidences, ["walkforward_id"], unique=True
    )
    op.create_index(op.f(f"ix_{evidences}_config_fingerprint"), evidences, ["config_fingerprint"])
    op.create_index(op.f(f"ix_{evidences}_dataset_fingerprint"), evidences, ["dataset_fingerprint"])

    splits = "kis_walkforward_splits"
    op.create_table(
        splits,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("walkforward_id", sa.String(64), nullable=False),
        sa.Column("split_index", sa.Integer(), nullable=False),
        sa.Column("train_start", sa.Date(), nullable=False),
        sa.Column("train_end", sa.Date(), nullable=False),
        sa.Column("test_start", sa.Date(), nullable=False),
        sa.Column("test_end", sa.Date(), nullable=False),
        sa.Column("train_result_fingerprint", sa.String(64), nullable=False),
        sa.Column("test_result_fingerprint", sa.String(64), nullable=False),
        sa.Column("is_sharpe", sa.String(40), nullable=False),
        sa.Column("oos_sharpe", sa.String(40), nullable=False),
        sa.Column("sharpe_degradation_pct", sa.String(40), nullable=False),
        sa.Column("oos_positive", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["walkforward_id"],
            ["kis_walkforward_evidences.walkforward_id"],
            ondelete="RESTRICT",
            name=op.f("fk_kis_walkforward_splits_walkforward_id_kis_walkforward_evidences"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_walkforward_splits")),
        sa.UniqueConstraint("walkforward_id", "split_index", name="split_unique"),
    )
    op.create_index(op.f(f"ix_{splits}_walkforward_id"), splits, ["walkforward_id"])

    axes = "kis_walkforward_sensitivity_axes"
    op.create_table(
        axes,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("walkforward_id", sa.String(64), nullable=False),
        sa.Column("parameter_name", sa.String(60), nullable=False),
        sa.Column("fragile", sa.Boolean(), nullable=False),
        sa.Column("fragile_reason", sa.String(120), nullable=False),
        sa.Column("sharpe_range", sa.String(40), nullable=False),
        sa.Column("total_return_range", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["walkforward_id"],
            ["kis_walkforward_evidences.walkforward_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_walkforward_sensitivity_axes_walkforward_id_kis_walkforward_evidences"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_walkforward_sensitivity_axes")),
        sa.UniqueConstraint("walkforward_id", "parameter_name", name="axis_unique"),
    )
    op.create_index(op.f(f"ix_{axes}_walkforward_id"), axes, ["walkforward_id"])

    reviews = "kis_walkforward_reviews"
    op.create_table(
        reviews,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("walkforward_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name=op.f("ck_kis_walkforward_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["walkforward_id"],
            ["kis_walkforward_evidences.walkforward_id"],
            ondelete="RESTRICT",
            name=op.f("fk_kis_walkforward_reviews_walkforward_id_kis_walkforward_evidences"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_walkforward_reviews")),
    )
    op.create_index(op.f(f"ix_{reviews}_review_id"), reviews, ["review_id"], unique=True)
    op.create_index(op.f(f"ix_{reviews}_walkforward_id"), reviews, ["walkforward_id"])


def downgrade() -> None:
    op.drop_table("kis_walkforward_reviews")
    op.drop_table("kis_walkforward_sensitivity_axes")
    op.drop_table("kis_walkforward_splits")
    op.drop_table("kis_walkforward_evidences")
    op.drop_table("kis_backtest_results")
