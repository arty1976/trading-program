"""P7J durable multi-run readiness, review, revocation, and supersession rows."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class KisVirtualMultirunReadinessRecord(Base):
    __tablename__ = "kis_virtual_multirun_readiness"
    __table_args__ = (
        CheckConstraint("status IN ('VIRTUAL_EXECUTION_REVIEW_READY', 'NOT_READY', 'FAIL')", name="status_valid"),
        CheckConstraint("run_count > 0 AND min_ready_runs >= 3", name="run_policy_valid"),
        CheckConstraint("replay_parity_rate >= 0 AND replay_parity_rate <= 1", name="replay_rate_valid"),
        CheckConstraint("failure_rate >= 0 AND failure_rate <= 1", name="failure_rate_valid"),
        CheckConstraint("rollback_rate >= 0 AND rollback_rate <= 1", name="rollback_rate_valid"),
        CheckConstraint("virtual_execution_allowed = false", name="virtual_execution_allowed_false"),
        CheckConstraint("submitted = false", name="submitted_false"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint("cash_order_endpoint_called = false", name="cash_order_endpoint_false"),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    run_count: Mapped[int] = mapped_column(Integer, nullable=False)
    session_count: Mapped[int] = mapped_column(Integer, nullable=False)
    strategy_count: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_count: Mapped[int] = mapped_column(Integer, nullable=False)
    period_days: Mapped[int] = mapped_column(Integer, nullable=False)
    total_executed_items: Mapped[int] = mapped_column(Integer, nullable=False)
    total_failed_items: Mapped[int] = mapped_column(Integer, nullable=False)
    total_skipped_items: Mapped[int] = mapped_column(Integer, nullable=False)
    total_cash_impact_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    gross_notional_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    estimated_cost_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    estimated_tax_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    estimated_slippage_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    symbol_count: Mapped[int] = mapped_column(Integer, nullable=False)
    positive_cash_impact_count: Mapped[int] = mapped_column(Integer, nullable=False)
    negative_cash_impact_count: Mapped[int] = mapped_column(Integer, nullable=False)
    max_single_run_loss_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    cumulative_pnl_proxy_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    replay_parity_rate: Mapped[Decimal] = mapped_column(Numeric(18, 12), nullable=False)
    failure_rate: Mapped[Decimal] = mapped_column(Numeric(18, 12), nullable=False)
    rollback_rate: Mapped[Decimal] = mapped_column(Numeric(18, 12), nullable=False)
    min_ready_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    metrics_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    promotion_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    paper_run_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    paper_session_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    input_fingerprints_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    reason_codes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    metrics_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    virtual_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualMultirunReadinessRunRecord(Base):
    __tablename__ = "kis_virtual_multirun_readiness_runs"
    __table_args__ = (
        UniqueConstraint("readiness_id", "paper_run_id", name="readiness_run_unique"),
        UniqueConstraint("readiness_id", "item_index", name="readiness_item_unique"),
        Index("ix_kis_virtual_multirun_readiness_runs_readiness", "readiness_id", "item_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_multirun_readiness.readiness_id", ondelete="RESTRICT"), nullable=False, index=True)
    paper_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    promotion_id: Mapped[str] = mapped_column(String(64), nullable=False)
    paper_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    run_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_companion_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_companion_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualMultirunReadinessReviewRecord(Base):
    __tablename__ = "kis_virtual_multirun_readiness_reviews"
    __table_args__ = (CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    readiness_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_multirun_readiness.readiness_id", ondelete="RESTRICT"), nullable=False, index=True)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualMultirunReadinessRevocationRecord(Base):
    __tablename__ = "kis_virtual_multirun_readiness_revocations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    revocation_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    readiness_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_multirun_readiness.readiness_id", ondelete="RESTRICT"), nullable=False, index=True)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualMultirunReadinessSupersessionRecord(Base):
    __tablename__ = "kis_virtual_multirun_readiness_supersessions"
    __table_args__ = (
        CheckConstraint("old_readiness_id != new_readiness_id", name="different_readiness"),
        UniqueConstraint("old_readiness_id", name="old_readiness_unique"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supersession_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    old_readiness_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_multirun_readiness.readiness_id", ondelete="RESTRICT"), nullable=False, index=True)
    new_readiness_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_multirun_readiness.readiness_id", ondelete="RESTRICT"), nullable=False, index=True)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    superseded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
