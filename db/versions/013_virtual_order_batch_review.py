"""Create P7E virtual-order batch persistence and review tables.

Revision ID: 013_virtual_order_batch_review
Revises: 012_virtual_order_simulation_review
Create Date: 2026-07-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "013_virtual_order_batch_review"
down_revision: Union[str, None] = "012_virtual_order_simulation_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kis_virtual_order_batches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("portfolio_snapshot_id", sa.String(120), nullable=False),
        sa.Column("portfolio_output_fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("readiness", sa.String(40), nullable=False),
        sa.Column("source_operator_review_state", sa.String(20), nullable=False),
        sa.Column("source_downstream_ready", sa.Boolean(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("batch_notional_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("turnover_rate", sa.String(80), nullable=False),
        sa.Column("impact_fingerprint", sa.String(64), nullable=False),
        sa.Column("replay_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("policy_evidence_json", sa.JSON(), nullable=False),
        sa.Column("impact_evidence_json", sa.JSON(), nullable=False),
        sa.Column("reason_codes_json", sa.JSON(), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False),
        sa.Column("order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("signing_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("cash_order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("live_auto_enabled", sa.Boolean(), nullable=False),
        sa.Column("kis_real_order_enabled", sa.Boolean(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('P7A_INTENTS', 'P7C_APPROVED_SIMULATIONS')", name=op.f("ck_kis_virtual_order_batches_source_valid")),
        sa.CheckConstraint("status IN ('BLOCKED', 'REJECTED')", name=op.f("ck_kis_virtual_order_batches_status_valid")),
        sa.CheckConstraint("readiness IN ('READY_FOR_SIMULATION', 'NOT_READY')", name=op.f("ck_kis_virtual_order_batches_readiness_valid")),
        sa.CheckConstraint("item_count > 0", name=op.f("ck_kis_virtual_order_batches_item_count_positive")),
        sa.CheckConstraint("batch_notional_krw >= 0", name=op.f("ck_kis_virtual_order_batches_notional_nonnegative")),
        sa.CheckConstraint("impact_fingerprint = replay_fingerprint", name=op.f("ck_kis_virtual_order_batches_impact_replay_fingerprint_match")),
        sa.CheckConstraint("submitted = false", name=op.f("ck_kis_virtual_order_batches_submitted_false")),
        sa.CheckConstraint("order_endpoint_called = false", name=op.f("ck_kis_virtual_order_batches_order_endpoint_false")),
        sa.CheckConstraint("signing_endpoint_called = false", name=op.f("ck_kis_virtual_order_batches_signing_endpoint_false")),
        sa.CheckConstraint("cash_order_endpoint_called = false", name=op.f("ck_kis_virtual_order_batches_cash_order_endpoint_false")),
        sa.CheckConstraint("oms_submit_attempted = false", name=op.f("ck_kis_virtual_order_batches_oms_submit_false")),
        sa.CheckConstraint("live_auto_enabled = false", name=op.f("ck_kis_virtual_order_batches_live_auto_false")),
        sa.CheckConstraint("kis_real_order_enabled = false", name=op.f("ck_kis_virtual_order_batches_kis_real_order_false")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_order_batches")),
    )
    op.create_index(op.f("ix_kis_virtual_order_batches_batch_id"), "kis_virtual_order_batches", ["batch_id"], unique=True)
    op.create_index("ix_kis_virtual_order_batches_created", "kis_virtual_order_batches", ["created_at"], unique=False)
    op.create_index("ix_kis_virtual_order_batches_source", "kis_virtual_order_batches", ["source", "created_at"], unique=False)

    op.create_table(
        "kis_virtual_order_batch_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_id", sa.String(64), nullable=False),
        sa.Column("item_index", sa.Integer(), nullable=False),
        sa.Column("client_intent_ref", sa.String(120), nullable=False),
        sa.Column("intent_fingerprint", sa.String(64), nullable=False),
        sa.Column("boundary_decision_id", sa.String(64), nullable=False),
        sa.Column("boundary_output_fingerprint", sa.String(64), nullable=False),
        sa.Column("symbol", sa.String(6), nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("limit_price_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("intended_notional_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("sector", sa.String(100), nullable=False),
        sa.Column("theme", sa.String(100), nullable=False),
        sa.Column("estimated_commission_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("estimated_tax_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("estimated_slippage_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("estimated_cash_impact_krw", sa.Numeric(30, 8), nullable=False),
        sa.Column("position_delta_quantity", sa.Integer(), nullable=False),
        sa.Column("intent_evidence_json", sa.JSON(), nullable=False),
        sa.Column("boundary_evidence_json", sa.JSON(), nullable=False),
        sa.Column("impact_evidence_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("item_index >= 0", name=op.f("ck_kis_virtual_order_batch_items_item_index_nonnegative")),
        sa.CheckConstraint("side IN ('BUY', 'SELL')", name=op.f("ck_kis_virtual_order_batch_items_side_valid")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_kis_virtual_order_batch_items_quantity_positive")),
        sa.CheckConstraint("limit_price_krw > 0", name=op.f("ck_kis_virtual_order_batch_items_limit_price_positive")),
        sa.CheckConstraint("intended_notional_krw > 0", name=op.f("ck_kis_virtual_order_batch_items_notional_positive")),
        sa.ForeignKeyConstraint(["batch_id"], ["kis_virtual_order_batches.batch_id"], name=op.f("fk_kis_virtual_order_batch_items_batch_id_kis_virtual_order_batches"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_order_batch_items")),
        sa.UniqueConstraint("batch_id", "client_intent_ref", name="uq_kis_virtual_batch_item_ref"),
        sa.UniqueConstraint("batch_id", "item_index", name="uq_kis_virtual_batch_item_index"),
    )
    op.create_index(op.f("ix_kis_virtual_order_batch_items_batch_id"), "kis_virtual_order_batch_items", ["batch_id"], unique=False)
    op.create_index("ix_kis_virtual_order_batch_items_symbol", "kis_virtual_order_batch_items", ["batch_id", "symbol"], unique=False)

    op.create_table(
        "kis_virtual_order_batch_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("batch_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name=op.f("ck_kis_virtual_order_batch_reviews_decision_valid")),
        sa.ForeignKeyConstraint(["batch_id"], ["kis_virtual_order_batches.batch_id"], name=op.f("fk_kis_virtual_order_batch_reviews_batch_id_kis_virtual_order_batches"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_order_batch_reviews")),
    )
    op.create_index(op.f("ix_kis_virtual_order_batch_reviews_review_id"), "kis_virtual_order_batch_reviews", ["review_id"], unique=True)
    op.create_index(op.f("ix_kis_virtual_order_batch_reviews_batch_id"), "kis_virtual_order_batch_reviews", ["batch_id"], unique=False)
    op.create_index("ix_kis_virtual_order_batch_reviews_batch", "kis_virtual_order_batch_reviews", ["batch_id", "reviewed_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_kis_virtual_order_batch_reviews_batch", table_name="kis_virtual_order_batch_reviews")
    op.drop_index(op.f("ix_kis_virtual_order_batch_reviews_batch_id"), table_name="kis_virtual_order_batch_reviews")
    op.drop_index(op.f("ix_kis_virtual_order_batch_reviews_review_id"), table_name="kis_virtual_order_batch_reviews")
    op.drop_table("kis_virtual_order_batch_reviews")
    op.drop_index("ix_kis_virtual_order_batch_items_symbol", table_name="kis_virtual_order_batch_items")
    op.drop_index(op.f("ix_kis_virtual_order_batch_items_batch_id"), table_name="kis_virtual_order_batch_items")
    op.drop_table("kis_virtual_order_batch_items")
    op.drop_index("ix_kis_virtual_order_batches_source", table_name="kis_virtual_order_batches")
    op.drop_index("ix_kis_virtual_order_batches_created", table_name="kis_virtual_order_batches")
    op.drop_index(op.f("ix_kis_virtual_order_batches_batch_id"), table_name="kis_virtual_order_batches")
    op.drop_table("kis_virtual_order_batches")
