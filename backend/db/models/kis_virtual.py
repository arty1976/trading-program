"""Durable, append-only P6I KIS virtual read-only evidence + audit tables.

Only safe smoke/read-only evidence is stored: no raw broker payload, no
account number, token, secret, hashkey, tr_id, or broker_order_id, and the
order/signing/OMS flags are constrained to false at the database boundary.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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


class KisVirtualReadonlySmokeRun(Base):
    __tablename__ = "kis_virtual_readonly_smoke_runs"
    __table_args__ = (
        CheckConstraint("status = 'PASS'", name="status_pass"),
        CheckConstraint("mode IN ('FIXTURE', 'REAL')", name="mode_valid"),
        CheckConstraint("network_calls >= 0", name="network_calls_nonnegative"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
        Index("ix_kis_virtual_smoke_runs_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    smoke_result_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    readiness_pack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_decision_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    portfolio_snapshot_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    portfolio_output_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    smoke_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    cash_count: Mapped[int] = mapped_column(Integer, nullable=False)
    position_count: Mapped[int] = mapped_column(Integer, nullable=False)
    pending_order_count: Mapped[int] = mapped_column(Integer, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    safe_details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class KisVirtualPortfolioStateEvidence(Base):
    __tablename__ = "kis_virtual_portfolio_state_evidence"
    __table_args__ = (
        CheckConstraint("status = 'PASS'", name="status_pass"),
        CheckConstraint(
            "cash_weight >= 0 AND cash_weight <= 1",
            name="cash_weight_unit_interval",
        ),
        CheckConstraint("position_count >= 0", name="position_count_nonnegative"),
        CheckConstraint(
            "pending_order_count >= 0", name="pending_order_count_nonnegative"
        ),
        Index("ix_kis_virtual_state_evidence_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evidence_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    smoke_result_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_virtual_readonly_smoke_runs.smoke_result_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    portfolio_snapshot_id: Mapped[str] = mapped_column(String(120), nullable=False)
    portfolio_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    cash_weight: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    position_count: Mapped[int] = mapped_column(Integer, nullable=False)
    pending_order_count: Mapped[int] = mapped_column(Integer, nullable=False)
    state_reason_codes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class KisVirtualOperatorReview(Base):
    __tablename__ = "kis_virtual_operator_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED')", name="decision_valid"
        ),
        Index(
            "ix_kis_virtual_operator_reviews_smoke",
            "smoke_result_id",
            "reviewed_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    smoke_result_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_virtual_readonly_smoke_runs.smoke_result_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
