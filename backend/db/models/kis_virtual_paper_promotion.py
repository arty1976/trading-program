"""P7H durable paper-run review and promotion evidence rows."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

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


class KisVirtualPaperRunReviewRecord(Base):
    __tablename__ = "kis_virtual_paper_run_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),
        Index("ix_kis_virtual_paper_run_reviews_run", "paper_run_id", "reviewed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    paper_run_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_batch_paper_runs.paper_run_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    execution_plan_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_virtual_batch_execution_plans.execution_plan_id",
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


class KisVirtualPaperRunPromotionEvidenceRecord(Base):
    __tablename__ = "kis_virtual_paper_run_promotion_evidence"
    __table_args__ = (
        CheckConstraint("status IN ('READY', 'NOT_READY', 'FAIL')", name="status_valid"),
        CheckConstraint(
            "paper_run_status IN ('COMPLETED', 'PARTIAL', 'ROLLED_BACK', 'FAILED')",
            name="paper_run_status_valid",
        ),
        CheckConstraint("item_count > 0", name="item_count_positive"),
        CheckConstraint(
            "executed_count >= 0 AND failed_count >= 0 AND skipped_count >= 0",
            name="counts_nonnegative",
        ),
        CheckConstraint(
            "status != 'READY' OR (paper_run_status = 'COMPLETED' AND "
            "executed_count = item_count AND failed_count = 0 AND skipped_count = 0)",
            name="ready_evidence_valid",
        ),
        CheckConstraint("ledger_fingerprint = replay_fingerprint", name="ledger_replay_match"),
        CheckConstraint("submitted = false", name="submitted_false"),
        CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
        CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
        CheckConstraint(
            "cash_order_endpoint_called = false", name="cash_order_endpoint_false"
        ),
        CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
        CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
        CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
        Index(
            "ix_kis_virtual_paper_run_promotion_plan",
            "execution_plan_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    promotion_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    paper_run_id: Mapped[str] = mapped_column(
        ForeignKey("kis_virtual_batch_paper_runs.paper_run_id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
        index=True,
    )
    execution_plan_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_virtual_batch_execution_plans.execution_plan_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    paper_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    paper_run_status: Mapped[str] = mapped_column(String(20), nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    executed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_cash_impact_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    total_position_delta_json: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    ledger_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_codes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
