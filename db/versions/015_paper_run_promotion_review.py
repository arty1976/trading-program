"""Create P7H paper-run review and promotion evidence tables.

Revision ID: 015_paper_run_promotion_review
Revises: 014_batch_execution_plan_paper_runner
Create Date: 2026-07-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "015_paper_run_promotion_review"
down_revision: Union[str, None] = "014_batch_execution_plan_paper_runner"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kis_virtual_paper_run_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("paper_run_id", sa.String(64), nullable=False),
        sa.Column("execution_plan_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED')",
            name=op.f("ck_kis_virtual_paper_run_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_run_id"],
            ["kis_virtual_batch_paper_runs.paper_run_id"],
            name=op.f(
                "fk_kis_virtual_paper_run_reviews_paper_run_id_kis_virtual_batch_paper_runs"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["execution_plan_id"],
            ["kis_virtual_batch_execution_plans.execution_plan_id"],
            name=op.f(
                "fk_kis_virtual_paper_run_reviews_execution_plan_id_kis_virtual_batch_execution_plans"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_paper_run_reviews")),
    )
    op.create_index(
        op.f("ix_kis_virtual_paper_run_reviews_review_id"),
        "kis_virtual_paper_run_reviews",
        ["review_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_kis_virtual_paper_run_reviews_paper_run_id"),
        "kis_virtual_paper_run_reviews",
        ["paper_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_kis_virtual_paper_run_reviews_execution_plan_id"),
        "kis_virtual_paper_run_reviews",
        ["execution_plan_id"],
        unique=False,
    )
    op.create_index(
        "ix_kis_virtual_paper_run_reviews_run",
        "kis_virtual_paper_run_reviews",
        ["paper_run_id", "reviewed_at"],
        unique=False,
    )

    op.create_table(
        "kis_virtual_paper_run_promotion_evidence",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("promotion_id", sa.String(64), nullable=False),
        sa.Column("paper_run_id", sa.String(64), nullable=False),
        sa.Column("execution_plan_id", sa.String(64), nullable=False),
        sa.Column("paper_session_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("paper_run_status", sa.String(20), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("executed_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("total_cash_impact_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("total_position_delta_json", sa.JSON(), nullable=False),
        sa.Column("ledger_fingerprint", sa.String(64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("reason_codes_json", sa.JSON(), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False),
        sa.Column("order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("signing_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("cash_order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("live_auto_enabled", sa.Boolean(), nullable=False),
        sa.Column("kis_real_order_enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('READY', 'NOT_READY', 'FAIL')",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_status_valid"),
        ),
        sa.CheckConstraint(
            "paper_run_status IN ('COMPLETED', 'PARTIAL', 'ROLLED_BACK', 'FAILED')",
            name=op.f(
                "ck_kis_virtual_paper_run_promotion_evidence_paper_run_status_valid"
            ),
        ),
        sa.CheckConstraint(
            "item_count > 0",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_item_count_positive"),
        ),
        sa.CheckConstraint(
            "executed_count >= 0 AND failed_count >= 0 AND skipped_count >= 0",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_counts_nonnegative"),
        ),
        sa.CheckConstraint(
            "status != 'READY' OR (paper_run_status = 'COMPLETED' AND "
            "executed_count = item_count AND failed_count = 0 AND skipped_count = 0)",
            name=op.f(
                "ck_kis_virtual_paper_run_promotion_evidence_ready_evidence_valid"
            ),
        ),
        sa.CheckConstraint(
            "ledger_fingerprint = replay_fingerprint",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_ledger_replay_match"),
        ),
        sa.CheckConstraint(
            "submitted = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_submitted_false"),
        ),
        sa.CheckConstraint(
            "order_endpoint_called = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_order_endpoint_false"),
        ),
        sa.CheckConstraint(
            "signing_endpoint_called = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_signing_endpoint_false"),
        ),
        sa.CheckConstraint(
            "cash_order_endpoint_called = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_cash_order_endpoint_false"),
        ),
        sa.CheckConstraint(
            "oms_submit_attempted = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_oms_submit_false"),
        ),
        sa.CheckConstraint(
            "live_auto_enabled = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_live_auto_false"),
        ),
        sa.CheckConstraint(
            "kis_real_order_enabled = false",
            name=op.f("ck_kis_virtual_paper_run_promotion_evidence_kis_real_order_false"),
        ),
        sa.ForeignKeyConstraint(
            ["paper_run_id"],
            ["kis_virtual_batch_paper_runs.paper_run_id"],
            name=op.f(
                "fk_kis_virtual_paper_run_promotion_evidence_paper_run_id_kis_virtual_batch_paper_runs"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["execution_plan_id"],
            ["kis_virtual_batch_execution_plans.execution_plan_id"],
            name=op.f(
                "fk_kis_virtual_paper_run_promotion_evidence_execution_plan_id_kis_virtual_batch_execution_plans"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_virtual_paper_run_promotion_evidence")
        ),
    )
    op.create_index(
        op.f("ix_kis_virtual_paper_run_promotion_evidence_promotion_id"),
        "kis_virtual_paper_run_promotion_evidence",
        ["promotion_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_kis_virtual_paper_run_promotion_evidence_paper_run_id"),
        "kis_virtual_paper_run_promotion_evidence",
        ["paper_run_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_kis_virtual_paper_run_promotion_evidence_execution_plan_id"),
        "kis_virtual_paper_run_promotion_evidence",
        ["execution_plan_id"],
        unique=False,
    )
    op.create_index(
        "ix_kis_virtual_paper_run_promotion_plan",
        "kis_virtual_paper_run_promotion_evidence",
        ["execution_plan_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_kis_virtual_paper_run_promotion_plan",
        table_name="kis_virtual_paper_run_promotion_evidence",
    )
    op.drop_index(
        op.f("ix_kis_virtual_paper_run_promotion_evidence_execution_plan_id"),
        table_name="kis_virtual_paper_run_promotion_evidence",
    )
    op.drop_index(
        op.f("ix_kis_virtual_paper_run_promotion_evidence_paper_run_id"),
        table_name="kis_virtual_paper_run_promotion_evidence",
    )
    op.drop_index(
        op.f("ix_kis_virtual_paper_run_promotion_evidence_promotion_id"),
        table_name="kis_virtual_paper_run_promotion_evidence",
    )
    op.drop_table("kis_virtual_paper_run_promotion_evidence")
    op.drop_index(
        "ix_kis_virtual_paper_run_reviews_run",
        table_name="kis_virtual_paper_run_reviews",
    )
    op.drop_index(
        op.f("ix_kis_virtual_paper_run_reviews_execution_plan_id"),
        table_name="kis_virtual_paper_run_reviews",
    )
    op.drop_index(
        op.f("ix_kis_virtual_paper_run_reviews_paper_run_id"),
        table_name="kis_virtual_paper_run_reviews",
    )
    op.drop_index(
        op.f("ix_kis_virtual_paper_run_reviews_review_id"),
        table_name="kis_virtual_paper_run_reviews",
    )
    op.drop_table("kis_virtual_paper_run_reviews")
