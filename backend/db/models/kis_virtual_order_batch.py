"""P7E durable virtual-order batch, item, and review rows."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class KisVirtualOrderBatchRecord(Base):
    __tablename__ = "kis_virtual_order_batches"
    __table_args__ = (
        CheckConstraint(
            "source IN ('P7A_INTENTS', 'P7C_APPROVED_SIMULATIONS')",
            name="source_valid",
        ),
        CheckConstraint("status IN ('BLOCKED', 'REJECTED')", name="status_valid"),
        CheckConstraint(
            "readiness IN ('READY_FOR_SIMULATION', 'NOT_READY')",
            name="readiness_valid",
        ),
        CheckConstraint("item_count > 0", name="item_count_positive"),
        CheckConstraint("batch_notional_krw >= 0", name="notional_nonnegative"),
        CheckConstraint(
            "impact_fingerprint = replay_fingerprint",
            name="impact_replay_fingerprint_match",
        ),
        CheckConstraint("submitted = false", name="submitted_false"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint(
            "cash_order_endpoint_called = false", name="cash_order_endpoint_false"
        ),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
        Index("ix_kis_virtual_order_batches_created", "created_at"),
        Index("ix_kis_virtual_order_batches_source", "source", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    portfolio_snapshot_id: Mapped[str] = mapped_column(String(120), nullable=False)
    portfolio_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    readiness: Mapped[str] = mapped_column(String(40), nullable=False)
    source_operator_review_state: Mapped[str] = mapped_column(String(20), nullable=False)
    source_downstream_ready: Mapped[bool] = mapped_column(Boolean, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_notional_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    turnover_rate: Mapped[str] = mapped_column(String(80), nullable=False)
    impact_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    impact_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    reason_codes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualOrderBatchItemRecord(Base):
    __tablename__ = "kis_virtual_order_batch_items"
    __table_args__ = (
        CheckConstraint("item_index >= 0", name="item_index_nonnegative"),
        CheckConstraint("side IN ('BUY', 'SELL')", name="side_valid"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("limit_price_krw > 0", name="limit_price_positive"),
        CheckConstraint("intended_notional_krw > 0", name="notional_positive"),
        UniqueConstraint("batch_id", "item_index", name="uq_kis_virtual_batch_item_index"),
        UniqueConstraint(
            "batch_id", "client_intent_ref", name="uq_kis_virtual_batch_item_ref"
        ),
        Index("ix_kis_virtual_order_batch_items_symbol", "batch_id", "symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_order_batches.batch_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    client_intent_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    intent_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    boundary_decision_id: Mapped[str] = mapped_column(String(64), nullable=False)
    boundary_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    limit_price_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    intended_notional_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    sector: Mapped[str] = mapped_column(String(100), nullable=False)
    theme: Mapped[str] = mapped_column(String(100), nullable=False)
    estimated_commission_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    estimated_tax_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    estimated_slippage_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    estimated_cash_impact_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    position_delta_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    intent_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    boundary_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    impact_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualOrderBatchReviewRecord(Base):
    __tablename__ = "kis_virtual_order_batch_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED')", name="decision_valid"
        ),
        Index("ix_kis_virtual_order_batch_reviews_batch", "batch_id", "reviewed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_order_batches.batch_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
