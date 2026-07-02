"""P8F durable pre-trade risk evaluation, candidate, check, and review rows."""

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


class KisVirtualPretradeRiskEvaluationRecord(Base):
    __tablename__ = "kis_virtual_pretrade_risk_evaluations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RISK_PASS', 'RISK_REJECT', 'FAIL')",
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
    evaluation_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    policy_version: Mapped[str] = mapped_column(String(120), nullable=False)
    policy_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_notional_krw: Mapped[str] = mapped_column(String(40), nullable=False)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    context_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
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


class KisVirtualPretradeRiskCandidateRecord(Base):
    __tablename__ = "kis_virtual_pretrade_risk_candidates"
    __table_args__ = (
        CheckConstraint("side IN ('BUY', 'SELL')", name="side_valid"),
        CheckConstraint("submitted = false", name="candidate_submitted_false"),
        UniqueConstraint("evaluation_id", "internal_order_id", name="candidate_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_pretrade_risk_evaluations.evaluation_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    internal_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_intent_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    limit_price_krw: Mapped[str] = mapped_column(String(40), nullable=False)
    notional_krw: Mapped[str] = mapped_column(String(40), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(120), nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    draft_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualPretradeRiskCheckResultRecord(Base):
    __tablename__ = "kis_virtual_pretrade_risk_check_results"
    __table_args__ = (
        UniqueConstraint("evaluation_id", "check_name", name="check_result_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_pretrade_risk_evaluations.evaluation_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    check_name: Mapped[str] = mapped_column(String(120), nullable=False)
    evaluated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    missing_context: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualPretradeRiskReviewRecord(Base):
    __tablename__ = "kis_virtual_pretrade_risk_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    evaluation_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_pretrade_risk_evaluations.evaluation_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
