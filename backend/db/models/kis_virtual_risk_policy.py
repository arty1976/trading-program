"""P8D durable versioned risk-policy, check, review, revocation, supersession rows."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class KisVirtualRiskPolicyRecord(Base):
    __tablename__ = "kis_virtual_risk_policies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RISK_POLICY_READY', 'NOT_READY', 'FAIL')",
            name="status_valid",
        ),
        CheckConstraint("network_calls = 0", name="network_calls_zero"),
        CheckConstraint("virtual_execution_allowed = false", name="virtual_execution_false"),
        CheckConstraint("order_submission_allowed = false", name="order_submission_false"),
        CheckConstraint("hashkey_allowed = false", name="hashkey_allowed_false"),
        CheckConstraint("signing_allowed = false", name="signing_allowed_false"),
        CheckConstraint("cash_order_allowed = false", name="cash_order_allowed_false"),
        CheckConstraint("oms_submit_allowed = false", name="oms_submit_allowed_false"),
        CheckConstraint("submitted = false", name="submitted_false"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint("cash_order_endpoint_called = false", name="cash_order_endpoint_false"),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    policy_version: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    design_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    design_status: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    max_order_notional_krw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_batch_notional_krw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_daily_notional_krw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_symbol_exposure_pct: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_sector_exposure_pct: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_loss_limit_krw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_open_orders: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_cash_buffer_krw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_price_deviation_bps: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_stale_quote_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allowed_market_sessions_json: Mapped[list] = mapped_column(JSON, nullable=False)
    policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    design_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    virtual_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_submission_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    hashkey_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualRiskPolicyCheckRecord(Base):
    __tablename__ = "kis_virtual_risk_policy_checks"
    __table_args__ = (
        UniqueConstraint("policy_id", "check_name", name="policy_check_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_risk_policies.policy_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    check_name: Mapped[str] = mapped_column(String(120), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    check_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualRiskPolicyReviewRecord(Base):
    __tablename__ = "kis_virtual_risk_policy_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    policy_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_risk_policies.policy_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualRiskPolicyRevocationRecord(Base):
    __tablename__ = "kis_virtual_risk_policy_revocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    revocation_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    policy_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_risk_policies.policy_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualRiskPolicySupersessionRecord(Base):
    __tablename__ = "kis_virtual_risk_policy_supersessions"
    __table_args__ = (
        CheckConstraint("old_policy_id != new_policy_id", name="different_policy"),
        UniqueConstraint("old_policy_id", name="old_policy_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supersession_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    old_policy_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_risk_policies.policy_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    new_policy_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_risk_policies.policy_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    superseded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
