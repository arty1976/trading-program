"""P8B durable live-gate design, review, revocation, and supersession rows."""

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


class KisVirtualLiveGateDesignRecord(Base):
    __tablename__ = "kis_virtual_live_gate_designs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DESIGN_READY', 'NOT_READY', 'FAIL')",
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
    design_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    operator_package_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    package_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    design_policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_policy_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    oms_boundary_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    live_gate_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reconciliation_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    operator_approval_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    kill_switch_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    audit_log_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_contract_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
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


class KisVirtualLiveGateDesignReviewRecord(Base):
    __tablename__ = "kis_virtual_live_gate_design_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    design_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_live_gate_designs.design_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualLiveGateDesignRevocationRecord(Base):
    __tablename__ = "kis_virtual_live_gate_design_revocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    revocation_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    design_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_live_gate_designs.design_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualLiveGateDesignSupersessionRecord(Base):
    __tablename__ = "kis_virtual_live_gate_design_supersessions"
    __table_args__ = (
        CheckConstraint("old_design_id != new_design_id", name="different_design"),
        UniqueConstraint("old_design_id", name="old_design_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supersession_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    old_design_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_live_gate_designs.design_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    new_design_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_live_gate_designs.design_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    superseded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
