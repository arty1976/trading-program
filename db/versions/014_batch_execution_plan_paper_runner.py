"""Create P7G execution-plan and paper-run tables.

Revision ID: 014_batch_execution_plan_paper_runner
Revises: 013_virtual_order_batch_review
Create Date: 2026-07-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "014_batch_execution_plan_paper_runner"
down_revision: Union[str, None] = "013_virtual_order_batch_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kis_virtual_batch_execution_plans",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("execution_plan_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("batch_id", sa.String(64), nullable=False),
        sa.Column("batch_fingerprint", sa.String(64), nullable=False),
        sa.Column("paper_session_id", sa.String(64), nullable=False),
        sa.Column("rollback_policy", sa.String(20), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("plan_fingerprint", sa.String(64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("plan_evidence_json", sa.JSON(), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False),
        sa.Column("order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("signing_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("cash_order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("live_auto_enabled", sa.Boolean(), nullable=False),
        sa.Column("kis_real_order_enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status = 'PLAN_CREATED'", name=op.f("ck_kis_virtual_batch_execution_plans_status_created")),
        sa.CheckConstraint("rollback_policy IN ('ALL_OR_NONE', 'BEST_EFFORT')", name=op.f("ck_kis_virtual_batch_execution_plans_rollback_policy_valid")),
        sa.CheckConstraint("item_count > 0", name=op.f("ck_kis_virtual_batch_execution_plans_item_count_positive")),
        sa.CheckConstraint("plan_fingerprint = output_fingerprint", name=op.f("ck_kis_virtual_batch_execution_plans_plan_output_match")),
        sa.CheckConstraint("submitted = false", name=op.f("ck_kis_virtual_batch_execution_plans_submitted_false")),
        sa.CheckConstraint("order_endpoint_called = false", name=op.f("ck_kis_virtual_batch_execution_plans_order_endpoint_false")),
        sa.CheckConstraint("signing_endpoint_called = false", name=op.f("ck_kis_virtual_batch_execution_plans_signing_endpoint_false")),
        sa.CheckConstraint("cash_order_endpoint_called = false", name=op.f("ck_kis_virtual_batch_execution_plans_cash_order_endpoint_false")),
        sa.CheckConstraint("oms_submit_attempted = false", name=op.f("ck_kis_virtual_batch_execution_plans_oms_submit_false")),
        sa.CheckConstraint("live_auto_enabled = false", name=op.f("ck_kis_virtual_batch_execution_plans_live_auto_false")),
        sa.CheckConstraint("kis_real_order_enabled = false", name=op.f("ck_kis_virtual_batch_execution_plans_kis_real_order_false")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_batch_execution_plans")),
    )
    op.create_index(op.f("ix_kis_virtual_batch_execution_plans_execution_plan_id"), "kis_virtual_batch_execution_plans", ["execution_plan_id"], unique=True)
    op.create_index("ix_kis_virtual_batch_execution_plans_created", "kis_virtual_batch_execution_plans", ["created_at"], unique=False)

    op.create_table(
        "kis_virtual_batch_execution_plan_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("execution_plan_id", sa.String(64), nullable=False),
        sa.Column("item_index", sa.Integer(), nullable=False),
        sa.Column("planned_order_ref", sa.String(64), nullable=False),
        sa.Column("client_intent_ref", sa.String(120), nullable=False),
        sa.Column("symbol", sa.String(6), nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("limit_price_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("planned_notional_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("on_failure", sa.String(20), nullable=False),
        sa.Column("item_fingerprint", sa.String(64), nullable=False),
        sa.Column("item_evidence_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("item_index >= 0", name=op.f("ck_kis_virtual_batch_execution_plan_items_item_index_nonnegative")),
        sa.CheckConstraint("side IN ('BUY', 'SELL')", name=op.f("ck_kis_virtual_batch_execution_plan_items_side_valid")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_kis_virtual_batch_execution_plan_items_quantity_positive")),
        sa.CheckConstraint("limit_price_krw > 0", name=op.f("ck_kis_virtual_batch_execution_plan_items_limit_price_positive")),
        sa.ForeignKeyConstraint(["execution_plan_id"], ["kis_virtual_batch_execution_plans.execution_plan_id"], name=op.f("fk_kis_virtual_batch_execution_plan_items_execution_plan_id_kis_virtual_batch_execution_plans"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_batch_execution_plan_items")),
        sa.UniqueConstraint("execution_plan_id", "item_index", name="uq_kis_virtual_execution_plan_item_index"),
        sa.UniqueConstraint("execution_plan_id", "planned_order_ref", name="uq_kis_virtual_execution_plan_order_ref"),
    )
    op.create_index(op.f("ix_kis_virtual_batch_execution_plan_items_execution_plan_id"), "kis_virtual_batch_execution_plan_items", ["execution_plan_id"], unique=False)

    op.create_table(
        "kis_virtual_batch_paper_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_run_id", sa.String(64), nullable=False),
        sa.Column("execution_plan_id", sa.String(64), nullable=False),
        sa.Column("paper_session_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("rollback_policy", sa.String(20), nullable=False),
        sa.Column("executed_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("total_cash_impact_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("total_position_delta_json", sa.JSON(), nullable=False),
        sa.Column("ledger_fingerprint", sa.String(64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(64), nullable=False),
        sa.Column("reason_codes_json", sa.JSON(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("run_evidence_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('COMPLETED', 'PARTIAL', 'ROLLED_BACK', 'FAILED')", name=op.f("ck_kis_virtual_batch_paper_runs_status_valid")),
        sa.CheckConstraint("rollback_policy IN ('ALL_OR_NONE', 'BEST_EFFORT')", name=op.f("ck_kis_virtual_batch_paper_runs_rollback_policy_valid")),
        sa.CheckConstraint("executed_count >= 0 AND failed_count >= 0 AND skipped_count >= 0", name=op.f("ck_kis_virtual_batch_paper_runs_counts_nonnegative")),
        sa.CheckConstraint("ledger_fingerprint = replay_fingerprint", name=op.f("ck_kis_virtual_batch_paper_runs_ledger_replay_match")),
        sa.ForeignKeyConstraint(["execution_plan_id"], ["kis_virtual_batch_execution_plans.execution_plan_id"], name=op.f("fk_kis_virtual_batch_paper_runs_execution_plan_id_kis_virtual_batch_execution_plans"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_batch_paper_runs")),
    )
    op.create_index(op.f("ix_kis_virtual_batch_paper_runs_paper_run_id"), "kis_virtual_batch_paper_runs", ["paper_run_id"], unique=True)
    op.create_index(op.f("ix_kis_virtual_batch_paper_runs_execution_plan_id"), "kis_virtual_batch_paper_runs", ["execution_plan_id"], unique=False)
    op.create_index("ix_kis_virtual_batch_paper_runs_plan", "kis_virtual_batch_paper_runs", ["execution_plan_id", "created_at"], unique=False)

    op.create_table(
        "kis_virtual_batch_paper_run_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("paper_run_id", sa.String(64), nullable=False),
        sa.Column("item_index", sa.Integer(), nullable=False),
        sa.Column("planned_order_ref", sa.String(64), nullable=False),
        sa.Column("paper_order_id", sa.String(64), nullable=False),
        sa.Column("simulated_fill_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("cash_impact_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("position_delta_quantity", sa.Integer(), nullable=False),
        sa.Column("item_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("item_index >= 0", name=op.f("ck_kis_virtual_batch_paper_run_items_item_index_nonnegative")),
        sa.CheckConstraint("status IN ('FILLED', 'PARTIAL', 'CANCELLED', 'EXPIRED', 'FAILED', 'SKIPPED', 'ROLLED_BACK')", name=op.f("ck_kis_virtual_batch_paper_run_items_status_valid")),
        sa.ForeignKeyConstraint(["paper_run_id"], ["kis_virtual_batch_paper_runs.paper_run_id"], name=op.f("fk_kis_virtual_batch_paper_run_items_paper_run_id_kis_virtual_batch_paper_runs"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_batch_paper_run_items")),
        sa.UniqueConstraint("paper_run_id", "item_index", name="uq_kis_virtual_paper_run_item_index"),
    )
    op.create_index(op.f("ix_kis_virtual_batch_paper_run_items_paper_run_id"), "kis_virtual_batch_paper_run_items", ["paper_run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_kis_virtual_batch_paper_run_items_paper_run_id"), table_name="kis_virtual_batch_paper_run_items")
    op.drop_table("kis_virtual_batch_paper_run_items")
    op.drop_index("ix_kis_virtual_batch_paper_runs_plan", table_name="kis_virtual_batch_paper_runs")
    op.drop_index(op.f("ix_kis_virtual_batch_paper_runs_execution_plan_id"), table_name="kis_virtual_batch_paper_runs")
    op.drop_index(op.f("ix_kis_virtual_batch_paper_runs_paper_run_id"), table_name="kis_virtual_batch_paper_runs")
    op.drop_table("kis_virtual_batch_paper_runs")
    op.drop_index(op.f("ix_kis_virtual_batch_execution_plan_items_execution_plan_id"), table_name="kis_virtual_batch_execution_plan_items")
    op.drop_table("kis_virtual_batch_execution_plan_items")
    op.drop_index("ix_kis_virtual_batch_execution_plans_created", table_name="kis_virtual_batch_execution_plans")
    op.drop_index(op.f("ix_kis_virtual_batch_execution_plans_execution_plan_id"), table_name="kis_virtual_batch_execution_plans")
    op.drop_table("kis_virtual_batch_execution_plans")
