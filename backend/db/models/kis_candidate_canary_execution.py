"""P8S append-only persistence rows for P8R candidate scoring canary execution evidence.

These tables persist the read-only ``CandidateScoringCanaryExecutionEvidence``
produced by P8R together with its daily observation rows, aggregate rollback-rule
rows, and operator review decisions. Every safety flag is pinned to ``false`` and
``network_calls`` to ``0`` at the database constraint level so that a persisted
canary execution can never claim any order/submission/ranking-application
authority.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


# P8R execution evidence carries 18 no-submit permission flags; all pinned false.
_FALSE_CHECKS = (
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
    CheckConstraint("ranking_replacement_allowed = false", name="ranking_replacement_false"),
    CheckConstraint(
        "target_weight_replacement_allowed = false", name="target_weight_replacement_false"
    ),
    CheckConstraint("order_intent_allowed = false", name="order_intent_false"),
    CheckConstraint("paper_order_allowed = false", name="paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="oms_draft_false"),
)


class KisCandidateCanaryExecutionRecord(Base):
    __tablename__ = "kis_candidate_canary_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CANARY_OBSERVED', 'CANARY_BREACH_DETECTED', "
            "'EXECUTION_BLOCKED', 'NOT_READY', 'FAIL')",
            name="execution_status_valid",
        ),
        CheckConstraint("network_calls = 0", name="execution_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(
        String(120), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    source_plan_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    source_plan_output_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    observation_day_count: Mapped[int] = mapped_column(Integer, nullable=False)
    breach_day_count: Mapped[int] = mapped_column(Integer, nullable=False)
    breach_day_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    replay_parity_failure_count: Mapped[int] = mapped_column(Integer, nullable=False)
    mean_top_n_overlap_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    worst_top_n_overlap_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    mean_rank_delta: Mapped[str] = mapped_column(String(40), nullable=False)
    worst_rank_delta: Mapped[str] = mapped_column(String(40), nullable=False)
    mean_churn_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    worst_churn_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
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
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    order_intent_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    paper_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_draft_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateCanaryExecutionDayRecord(Base):
    __tablename__ = "kis_candidate_canary_execution_days"
    __table_args__ = (
        UniqueConstraint("execution_id", "as_of_date", name="canary_execution_day_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_canary_executions.execution_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    legacy_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    adopted_output_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    top_n_overlap_ratio: Mapped[str | None] = mapped_column(String(40), nullable=True)
    top_n_drift_ratio: Mapped[str | None] = mapped_column(String(40), nullable=True)
    mean_rank_delta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_rank_delta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sector_shift_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_churn_ratio: Mapped[str | None] = mapped_column(String(40), nullable=True)
    replay_parity_passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    breach_detected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    breach_reason_codes: Mapped[list] = mapped_column(JSON, nullable=False)
    rollback_rule_results: Mapped[list] = mapped_column(JSON, nullable=False)
    observation_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateCanaryExecutionRollbackRuleRecord(Base):
    __tablename__ = "kis_candidate_canary_execution_rollback_rules"
    __table_args__ = (
        UniqueConstraint(
            "execution_id", "rule_id", name="canary_execution_rule_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_canary_executions.execution_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    rule_id: Mapped[str] = mapped_column(String(80), nullable=False)
    metric: Mapped[str] = mapped_column(String(80), nullable=False)
    evaluation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    breach_count: Mapped[int] = mapped_column(Integer, nullable=False)
    breach_day_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateCanaryExecutionReviewRecord(Base):
    __tablename__ = "kis_candidate_canary_execution_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED')", name="canary_execution_decision_valid"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    execution_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_canary_executions.execution_id",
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
