"""P7G durable batch execution-plan and paper-run rows."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class KisVirtualBatchExecutionPlanRecord(Base):
    __tablename__ = "kis_virtual_batch_execution_plans"
    __table_args__ = (
        CheckConstraint("status = 'PLAN_CREATED'", name="status_created"),
        CheckConstraint("rollback_policy IN ('ALL_OR_NONE', 'BEST_EFFORT')", name="rollback_policy_valid"),
        CheckConstraint("item_count > 0", name="item_count_positive"),
        CheckConstraint("plan_fingerprint = output_fingerprint", name="plan_output_match"),
        CheckConstraint("submitted = false", name="submitted_false"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint("cash_order_endpoint_called = false", name="cash_order_endpoint_false"),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
        Index("ix_kis_virtual_batch_execution_plans_created", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_plan_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    paper_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_policy: Mapped[str] = mapped_column(String(20), nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    plan_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualBatchExecutionPlanItemRecord(Base):
    __tablename__ = "kis_virtual_batch_execution_plan_items"
    __table_args__ = (
        CheckConstraint("item_index >= 0", name="item_index_nonnegative"),
        CheckConstraint("side IN ('BUY', 'SELL')", name="side_valid"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("limit_price_krw > 0", name="limit_price_positive"),
        UniqueConstraint("execution_plan_id", "item_index", name="uq_kis_virtual_execution_plan_item_index"),
        UniqueConstraint("execution_plan_id", "planned_order_ref", name="uq_kis_virtual_execution_plan_order_ref"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_plan_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_batch_execution_plans.execution_plan_id", ondelete="RESTRICT"), nullable=False, index=True)
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    planned_order_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    client_intent_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    limit_price_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    planned_notional_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    on_failure: Mapped[str] = mapped_column(String(20), nullable=False)
    item_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    item_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualBatchPaperRunRecord(Base):
    __tablename__ = "kis_virtual_batch_paper_runs"
    __table_args__ = (
        CheckConstraint("status IN ('COMPLETED', 'PARTIAL', 'ROLLED_BACK', 'FAILED')", name="status_valid"),
        CheckConstraint("rollback_policy IN ('ALL_OR_NONE', 'BEST_EFFORT')", name="rollback_policy_valid"),
        CheckConstraint("executed_count >= 0 AND failed_count >= 0 AND skipped_count >= 0", name="counts_nonnegative"),
        CheckConstraint("ledger_fingerprint = replay_fingerprint", name="ledger_replay_match"),
        Index("ix_kis_virtual_batch_paper_runs_plan", "execution_plan_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_run_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    execution_plan_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_batch_execution_plans.execution_plan_id", ondelete="RESTRICT"), nullable=False, index=True)
    paper_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    rollback_policy: Mapped[str] = mapped_column(String(20), nullable=False)
    executed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_cash_impact_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    total_position_delta_json: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    ledger_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_codes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    run_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisVirtualBatchPaperRunItemRecord(Base):
    __tablename__ = "kis_virtual_batch_paper_run_items"
    __table_args__ = (
        CheckConstraint("item_index >= 0", name="item_index_nonnegative"),
        CheckConstraint("status IN ('FILLED', 'PARTIAL', 'CANCELLED', 'EXPIRED', 'FAILED', 'SKIPPED', 'ROLLED_BACK')", name="status_valid"),
        UniqueConstraint("paper_run_id", "item_index", name="uq_kis_virtual_paper_run_item_index"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_run_id: Mapped[str] = mapped_column(ForeignKey("kis_virtual_batch_paper_runs.paper_run_id", ondelete="RESTRICT"), nullable=False, index=True)
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    planned_order_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    paper_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    simulated_fill_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    cash_impact_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    position_delta_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    item_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
