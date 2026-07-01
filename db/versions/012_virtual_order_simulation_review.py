"""Create P7C virtual-order simulation reconciliation/review tables.

Revision ID: 012_virtual_order_simulation_review
Revises: 011_kis_virtual_readonly_evidence
Create Date: 2026-07-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "012_virtual_order_simulation_review"
down_revision: Union[str, None] = "011_kis_virtual_readonly_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kis_virtual_order_simulation_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("simulation_result_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("boundary_decision_id", sa.String(length=64), nullable=False),
        sa.Column("simulated_order_id", sa.String(length=64), nullable=False),
        sa.Column("simulated_fill_id", sa.String(length=64), nullable=True),
        sa.Column("paper_session_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=6), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=False),
        sa.Column("fill_mode", sa.String(length=20), nullable=False),
        sa.Column("order_status", sa.String(length=30), nullable=False),
        sa.Column("fill_status", sa.String(length=30), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("filled_quantity", sa.Integer(), nullable=False),
        sa.Column("limit_price_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("fill_price_krw", sa.Numeric(30, 8), nullable=True),
        sa.Column("cash_impact_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("position_delta_quantity", sa.Integer(), nullable=False),
        sa.Column("cost_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("tax_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("slippage_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("ledger_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("output_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False),
        sa.Column("order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("signing_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("cash_order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("live_auto_enabled", sa.Boolean(), nullable=False),
        sa.Column("kis_real_order_enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status = 'COMPLETED'", name=op.f("ck_kis_virtual_order_simulation_runs_status_completed")),
        sa.CheckConstraint("side IN ('BUY', 'SELL')", name=op.f("ck_kis_virtual_order_simulation_runs_side_valid")),
        sa.CheckConstraint("fill_mode IN ('FULL', 'PARTIAL', 'CANCEL', 'EXPIRE')", name=op.f("ck_kis_virtual_order_simulation_runs_fill_mode_valid")),
        sa.CheckConstraint("order_status IN ('FILLED', 'PARTIALLY_FILLED', 'CANCELLED', 'EXPIRED')", name=op.f("ck_kis_virtual_order_simulation_runs_order_status_valid")),
        sa.CheckConstraint("fill_status IS NULL OR fill_status IN ('FILLED', 'PARTIALLY_FILLED')", name=op.f("ck_kis_virtual_order_simulation_runs_fill_status_valid")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_kis_virtual_order_simulation_runs_quantity_positive")),
        sa.CheckConstraint("filled_quantity >= 0 AND filled_quantity <= quantity", name=op.f("ck_kis_virtual_order_simulation_runs_filled_quantity_valid")),
        sa.CheckConstraint("limit_price_krw > 0", name=op.f("ck_kis_virtual_order_simulation_runs_limit_price_positive")),
        sa.CheckConstraint("cost_krw >= 0", name=op.f("ck_kis_virtual_order_simulation_runs_cost_nonnegative")),
        sa.CheckConstraint("tax_krw >= 0", name=op.f("ck_kis_virtual_order_simulation_runs_tax_nonnegative")),
        sa.CheckConstraint("slippage_krw >= 0", name=op.f("ck_kis_virtual_order_simulation_runs_slippage_nonnegative")),
        sa.CheckConstraint("submitted = false", name=op.f("ck_kis_virtual_order_simulation_runs_submitted_false")),
        sa.CheckConstraint("order_endpoint_called = false", name=op.f("ck_kis_virtual_order_simulation_runs_order_endpoint_false")),
        sa.CheckConstraint("signing_endpoint_called = false", name=op.f("ck_kis_virtual_order_simulation_runs_signing_endpoint_false")),
        sa.CheckConstraint("cash_order_endpoint_called = false", name=op.f("ck_kis_virtual_order_simulation_runs_cash_order_endpoint_false")),
        sa.CheckConstraint("oms_submit_attempted = false", name=op.f("ck_kis_virtual_order_simulation_runs_oms_submit_false")),
        sa.CheckConstraint("live_auto_enabled = false", name=op.f("ck_kis_virtual_order_simulation_runs_live_auto_false")),
        sa.CheckConstraint("kis_real_order_enabled = false", name=op.f("ck_kis_virtual_order_simulation_runs_kis_real_order_false")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_order_simulation_runs")),
    )
    op.create_index(op.f("ix_kis_virtual_order_simulation_runs_simulation_result_id"), "kis_virtual_order_simulation_runs", ["simulation_result_id"], unique=True)
    op.create_index("ix_kis_virtual_order_sim_runs_created", "kis_virtual_order_simulation_runs", ["created_at"], unique=False)
    op.create_index("ix_kis_virtual_order_sim_runs_session", "kis_virtual_order_simulation_runs", ["paper_session_id"], unique=False)

    op.create_table(
        "kis_virtual_order_simulation_reconciliations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("reconciliation_id", sa.String(length=64), nullable=False),
        sa.Column("simulation_result_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("cash_delta_expected_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("cash_delta_actual_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("position_delta_expected_quantity", sa.Integer(), nullable=False),
        sa.Column("position_delta_actual_quantity", sa.Integer(), nullable=False),
        sa.Column("ledger_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("reason_codes_json", sa.JSON(), nullable=False),
        sa.Column("output_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('PASS', 'FAIL')", name=op.f("ck_kis_virtual_order_simulation_reconciliations_status_valid")),
        sa.ForeignKeyConstraint(["simulation_result_id"], ["kis_virtual_order_simulation_runs.simulation_result_id"], name=op.f("fk_kis_virtual_order_simulation_reconciliations_simulation_result_id_kis_virtual_order_simulation_runs"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_order_simulation_reconciliations")),
    )
    op.create_index(op.f("ix_kis_virtual_order_simulation_reconciliations_reconciliation_id"), "kis_virtual_order_simulation_reconciliations", ["reconciliation_id"], unique=True)
    op.create_index(op.f("ix_kis_virtual_order_simulation_reconciliations_simulation_result_id"), "kis_virtual_order_simulation_reconciliations", ["simulation_result_id"], unique=False)
    op.create_index("ix_kis_virtual_order_sim_reconciliations_result", "kis_virtual_order_simulation_reconciliations", ["simulation_result_id", "created_at"], unique=False)

    op.create_table(
        "kis_virtual_order_simulation_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(length=64), nullable=False),
        sa.Column("simulation_result_id", sa.String(length=64), nullable=False),
        sa.Column("operator_name", sa.String(length=120), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name=op.f("ck_kis_virtual_order_simulation_reviews_decision_valid")),
        sa.ForeignKeyConstraint(["simulation_result_id"], ["kis_virtual_order_simulation_runs.simulation_result_id"], name=op.f("fk_kis_virtual_order_simulation_reviews_simulation_result_id_kis_virtual_order_simulation_runs"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_order_simulation_reviews")),
    )
    op.create_index(op.f("ix_kis_virtual_order_simulation_reviews_review_id"), "kis_virtual_order_simulation_reviews", ["review_id"], unique=True)
    op.create_index(op.f("ix_kis_virtual_order_simulation_reviews_simulation_result_id"), "kis_virtual_order_simulation_reviews", ["simulation_result_id"], unique=False)
    op.create_index("ix_kis_virtual_order_sim_reviews_result", "kis_virtual_order_simulation_reviews", ["simulation_result_id", "reviewed_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_kis_virtual_order_sim_reviews_result", table_name="kis_virtual_order_simulation_reviews")
    op.drop_index(op.f("ix_kis_virtual_order_simulation_reviews_simulation_result_id"), table_name="kis_virtual_order_simulation_reviews")
    op.drop_index(op.f("ix_kis_virtual_order_simulation_reviews_review_id"), table_name="kis_virtual_order_simulation_reviews")
    op.drop_table("kis_virtual_order_simulation_reviews")
    op.drop_index("ix_kis_virtual_order_sim_reconciliations_result", table_name="kis_virtual_order_simulation_reconciliations")
    op.drop_index(op.f("ix_kis_virtual_order_simulation_reconciliations_simulation_result_id"), table_name="kis_virtual_order_simulation_reconciliations")
    op.drop_index(op.f("ix_kis_virtual_order_simulation_reconciliations_reconciliation_id"), table_name="kis_virtual_order_simulation_reconciliations")
    op.drop_table("kis_virtual_order_simulation_reconciliations")
    op.drop_index("ix_kis_virtual_order_sim_runs_session", table_name="kis_virtual_order_simulation_runs")
    op.drop_index("ix_kis_virtual_order_sim_runs_created", table_name="kis_virtual_order_simulation_runs")
    op.drop_index(op.f("ix_kis_virtual_order_simulation_runs_simulation_result_id"), table_name="kis_virtual_order_simulation_runs")
    op.drop_table("kis_virtual_order_simulation_runs")
