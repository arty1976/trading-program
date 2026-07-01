"""P7C durable virtual-order simulation, reconciliation, and review rows."""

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
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class KisVirtualOrderSimulationRun(Base):
    __tablename__ = "kis_virtual_order_simulation_runs"
    __table_args__ = (
        CheckConstraint("status = 'COMPLETED'", name="status_completed"),
        CheckConstraint("side IN ('BUY', 'SELL')", name="side_valid"),
        CheckConstraint(
            "fill_mode IN ('FULL', 'PARTIAL', 'CANCEL', 'EXPIRE')",
            name="fill_mode_valid",
        ),
        CheckConstraint(
            "order_status IN ('FILLED', 'PARTIALLY_FILLED', 'CANCELLED', 'EXPIRED')",
            name="order_status_valid",
        ),
        CheckConstraint(
            "fill_status IS NULL OR fill_status IN ('FILLED', 'PARTIALLY_FILLED')",
            name="fill_status_valid",
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "filled_quantity >= 0 AND filled_quantity <= quantity",
            name="filled_quantity_valid",
        ),
        CheckConstraint("limit_price_krw > 0", name="limit_price_positive"),
        CheckConstraint("cost_krw >= 0", name="cost_nonnegative"),
        CheckConstraint("tax_krw >= 0", name="tax_nonnegative"),
        CheckConstraint("slippage_krw >= 0", name="slippage_nonnegative"),
        CheckConstraint("submitted = false", name="submitted_false"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint(
            "cash_order_endpoint_called = false", name="cash_order_endpoint_false"
        ),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
        Index("ix_kis_virtual_order_sim_runs_created", "created_at"),
        Index("ix_kis_virtual_order_sim_runs_session", "paper_session_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_result_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    boundary_decision_id: Mapped[str] = mapped_column(String(64), nullable=False)
    simulated_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    simulated_fill_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    paper_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    fill_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    order_status: Mapped[str] = mapped_column(String(30), nullable=False)
    fill_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    filled_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    limit_price_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    fill_price_krw: Mapped[Decimal | None] = mapped_column(
        Numeric(30, 8), nullable=True
    )
    cash_impact_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    position_delta_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    tax_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    slippage_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    ledger_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualOrderSimulationReconciliation(Base):
    __tablename__ = "kis_virtual_order_simulation_reconciliations"
    __table_args__ = (
        CheckConstraint("status IN ('PASS', 'FAIL')", name="status_valid"),
        Index(
            "ix_kis_virtual_order_sim_reconciliations_result",
            "simulation_result_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reconciliation_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    simulation_result_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_virtual_order_simulation_runs.simulation_result_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    cash_delta_expected_krw: Mapped[Decimal] = mapped_column(
        Numeric(30, 8), nullable=False
    )
    cash_delta_actual_krw: Mapped[Decimal] = mapped_column(
        Numeric(30, 8), nullable=False
    )
    position_delta_expected_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    position_delta_actual_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    ledger_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_codes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualOrderSimulationReview(Base):
    __tablename__ = "kis_virtual_order_simulation_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED')", name="decision_valid"
        ),
        Index(
            "ix_kis_virtual_order_sim_reviews_result",
            "simulation_result_id",
            "reviewed_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    simulation_result_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_virtual_order_simulation_runs.simulation_result_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
