"""Create P7J multi-run readiness persistence and lifecycle tables.

Revision ID: 016_multirun_readiness_review
Revises: 015_paper_run_promotion_review
Create Date: 2026-07-02
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "016_multirun_readiness_review"
down_revision: Union[str, None] = "015_paper_run_promotion_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _false_checks(prefix: str) -> list[sa.CheckConstraint]:
    return [sa.CheckConstraint(f"{column} = false", name=op.f(f"ck_{prefix}_{name}")) for column, name in (
        ("submitted", "submitted_false"), ("order_endpoint_called", "order_endpoint_false"),
        ("signing_endpoint_called", "signing_endpoint_false"), ("cash_order_endpoint_called", "cash_order_endpoint_false"),
        ("oms_submit_attempted", "oms_submit_false"), ("live_auto_enabled", "live_auto_false"),
        ("kis_real_order_enabled", "kis_real_order_false"),
    )]


def upgrade() -> None:
    name = "kis_virtual_multirun_readiness"
    op.create_table(name,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("readiness_id", sa.String(64), nullable=False), sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(64), nullable=False), sa.Column("run_count", sa.Integer(), nullable=False),
        sa.Column("session_count", sa.Integer(), nullable=False), sa.Column("strategy_count", sa.Integer(), nullable=False),
        sa.Column("batch_count", sa.Integer(), nullable=False), sa.Column("period_days", sa.Integer(), nullable=False),
        sa.Column("total_executed_items", sa.Integer(), nullable=False), sa.Column("total_failed_items", sa.Integer(), nullable=False),
        sa.Column("total_skipped_items", sa.Integer(), nullable=False), sa.Column("total_cash_impact_krw", sa.Numeric(30,8), nullable=False),
        sa.Column("gross_notional_krw", sa.Numeric(30,8), nullable=False), sa.Column("estimated_cost_krw", sa.Numeric(30,8), nullable=False),
        sa.Column("estimated_tax_krw", sa.Numeric(30,8), nullable=False), sa.Column("estimated_slippage_krw", sa.Numeric(30,8), nullable=False),
        sa.Column("symbol_count", sa.Integer(), nullable=False), sa.Column("positive_cash_impact_count", sa.Integer(), nullable=False),
        sa.Column("negative_cash_impact_count", sa.Integer(), nullable=False), sa.Column("max_single_run_loss_krw", sa.Numeric(30,8), nullable=False),
        sa.Column("cumulative_pnl_proxy_krw", sa.Numeric(30,8), nullable=False), sa.Column("replay_parity_rate", sa.Numeric(18,12), nullable=False),
        sa.Column("failure_rate", sa.Numeric(18,12), nullable=False), sa.Column("rollback_rate", sa.Numeric(18,12), nullable=False),
        sa.Column("min_ready_runs", sa.Integer(), nullable=False), sa.Column("policy_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False), sa.Column("promotion_ids_json", sa.JSON(), nullable=False),
        sa.Column("paper_run_ids_json", sa.JSON(), nullable=False), sa.Column("paper_session_ids_json", sa.JSON(), nullable=False),
        sa.Column("input_fingerprints_json", sa.JSON(), nullable=False), sa.Column("reason_codes_json", sa.JSON(), nullable=False),
        sa.Column("policy_fingerprint", sa.String(64), nullable=False), sa.Column("metrics_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False), sa.Column("virtual_execution_allowed", sa.Boolean(), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False), sa.Column("order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("signing_endpoint_called", sa.Boolean(), nullable=False), sa.Column("cash_order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False), sa.Column("live_auto_enabled", sa.Boolean(), nullable=False),
        sa.Column("kis_real_order_enabled", sa.Boolean(), nullable=False), sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('VIRTUAL_EXECUTION_REVIEW_READY','NOT_READY','FAIL')", name=op.f("ck_kis_virtual_multirun_readiness_status_valid")),
        sa.CheckConstraint("run_count > 0 AND min_ready_runs >= 3", name=op.f("ck_kis_virtual_multirun_readiness_run_policy_valid")),
        sa.CheckConstraint("replay_parity_rate BETWEEN 0 AND 1", name=op.f("ck_kis_virtual_multirun_readiness_replay_rate_valid")),
        sa.CheckConstraint("failure_rate BETWEEN 0 AND 1", name=op.f("ck_kis_virtual_multirun_readiness_failure_rate_valid")),
        sa.CheckConstraint("rollback_rate BETWEEN 0 AND 1", name=op.f("ck_kis_virtual_multirun_readiness_rollback_rate_valid")),
        sa.CheckConstraint("virtual_execution_allowed = false", name=op.f("ck_kis_virtual_multirun_readiness_virtual_execution_allowed_false")),
        *_false_checks("kis_virtual_multirun_readiness"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_multirun_readiness")))
    op.create_index(op.f("ix_kis_virtual_multirun_readiness_readiness_id"), name, ["readiness_id"], unique=True)

    op.create_table("kis_virtual_multirun_readiness_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False), sa.Column("readiness_id", sa.String(64), nullable=False),
        sa.Column("paper_run_id", sa.String(64), nullable=False), sa.Column("promotion_id", sa.String(64), nullable=False),
        sa.Column("paper_session_id", sa.String(64), nullable=False), sa.Column("batch_id", sa.String(64), nullable=False),
        sa.Column("strategy_id", sa.String(120), nullable=True), sa.Column("run_fingerprint", sa.String(64), nullable=False),
        sa.Column("metric_companion_fingerprint", sa.String(64), nullable=False), sa.Column("metric_companion_json", sa.JSON(), nullable=False),
        sa.Column("item_index", sa.Integer(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["readiness_id"], ["kis_virtual_multirun_readiness.readiness_id"], ondelete="RESTRICT", name=op.f("fk_kis_virtual_multirun_readiness_runs_readiness_id_kis_virtual_multirun_readiness")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_multirun_readiness_runs")),
        sa.UniqueConstraint("readiness_id", "paper_run_id", name="readiness_run_unique"),
        sa.UniqueConstraint("readiness_id", "item_index", name="readiness_item_unique"))
    op.create_index(op.f("ix_kis_virtual_multirun_readiness_runs_readiness_id"), "kis_virtual_multirun_readiness_runs", ["readiness_id"])
    op.create_index(op.f("ix_kis_virtual_multirun_readiness_runs_paper_run_id"), "kis_virtual_multirun_readiness_runs", ["paper_run_id"])
    op.create_index("ix_kis_virtual_multirun_readiness_runs_readiness", "kis_virtual_multirun_readiness_runs", ["readiness_id", "item_index"])

    for table, id_col, extra_cols in (
        ("kis_virtual_multirun_readiness_reviews", "review_id", [sa.Column("decision", sa.String(20), nullable=False), sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False)]),
        ("kis_virtual_multirun_readiness_revocations", "revocation_id", [sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False)]),
    ):
        cols = [sa.Column("id", sa.Integer(), autoincrement=True, nullable=False), sa.Column(id_col, sa.String(64), nullable=False),
                sa.Column("readiness_id", sa.String(64), nullable=False), sa.Column("operator_name", sa.String(120), nullable=False),
                sa.Column("reason", sa.String(500), nullable=False), *extra_cols, sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)]
        constraints = [sa.ForeignKeyConstraint(["readiness_id"], ["kis_virtual_multirun_readiness.readiness_id"], ondelete="RESTRICT", name=op.f(f"fk_{table}_readiness_id_kis_virtual_multirun_readiness")), sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}"))]
        if table.endswith("reviews"):
            constraints.append(sa.CheckConstraint("decision IN ('APPROVED','REJECTED')", name=op.f("ck_kis_virtual_multirun_readiness_reviews_decision_valid")))
        op.create_table(table, *cols, *constraints)
        op.create_index(op.f(f"ix_{table}_{id_col}"), table, [id_col], unique=True)
        op.create_index(op.f(f"ix_{table}_readiness_id"), table, ["readiness_id"])

    op.create_table("kis_virtual_multirun_readiness_supersessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False), sa.Column("supersession_id", sa.String(64), nullable=False),
        sa.Column("old_readiness_id", sa.String(64), nullable=False), sa.Column("new_readiness_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False), sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("old_readiness_id != new_readiness_id", name=op.f("ck_kis_virtual_multirun_readiness_supersessions_different_readiness")),
        sa.ForeignKeyConstraint(["old_readiness_id"], ["kis_virtual_multirun_readiness.readiness_id"], ondelete="RESTRICT", name=op.f("fk_kis_virtual_multirun_readiness_supersessions_old_readiness_id_kis_virtual_multirun_readiness")),
        sa.ForeignKeyConstraint(["new_readiness_id"], ["kis_virtual_multirun_readiness.readiness_id"], ondelete="RESTRICT", name=op.f("fk_kis_virtual_multirun_readiness_supersessions_new_readiness_id_kis_virtual_multirun_readiness")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_multirun_readiness_supersessions")),
        sa.UniqueConstraint("old_readiness_id", name="old_readiness_unique"))
    op.create_index(op.f("ix_kis_virtual_multirun_readiness_supersessions_supersession_id"), "kis_virtual_multirun_readiness_supersessions", ["supersession_id"], unique=True)
    op.create_index(op.f("ix_kis_virtual_multirun_readiness_supersessions_old_readiness_id"), "kis_virtual_multirun_readiness_supersessions", ["old_readiness_id"])
    op.create_index(op.f("ix_kis_virtual_multirun_readiness_supersessions_new_readiness_id"), "kis_virtual_multirun_readiness_supersessions", ["new_readiness_id"])


def downgrade() -> None:
    op.drop_table("kis_virtual_multirun_readiness_supersessions")
    op.drop_table("kis_virtual_multirun_readiness_revocations")
    op.drop_table("kis_virtual_multirun_readiness_reviews")
    op.drop_table("kis_virtual_multirun_readiness_runs")
    op.drop_table("kis_virtual_multirun_readiness")
