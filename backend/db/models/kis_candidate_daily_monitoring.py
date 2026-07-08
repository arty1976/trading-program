"""P8Y append-only persistence rows for P8X daily capture monitoring summaries.

These tables persist the read-only ``DailyCaptureMonitoringSummary`` produced by
P8X together with its per trading-day entry rows, an incident row for every
day that needs attention (breach / missing / failed / shadow-inactive), operator
ACK / ESCALATE / DISMISS reviews, and the P8U ``REQUEST_ROLLBACK`` review
candidates an ESCALATE produces. Every safety flag is pinned to ``false`` and
``network_calls`` to ``0`` at the database constraint level so a persisted
monitoring summary can never claim any order/submission/ranking-replacement or
rollback-execution authority. Producing a rollback review candidate is
evidence-only; it never runs a P8U rollback and never replaces the P5C ranking.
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


# The P8X monitoring summary carries 23 no-submit permission flags; all false.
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
    CheckConstraint("kis_path_allowed = false", name="kis_path_allowed_false"),
    CheckConstraint("ranking_application_allowed = false", name="ranking_application_false"),
    CheckConstraint("ranking_replacement_allowed = false", name="ranking_replacement_false"),
    CheckConstraint(
        "candidate_selection_replacement_allowed = false",
        name="candidate_selection_replacement_false",
    ),
    CheckConstraint(
        "adopted_ranking_authoritative = false", name="adopted_ranking_authoritative_false"
    ),
    CheckConstraint(
        "target_weight_replacement_allowed = false", name="target_weight_replacement_false"
    ),
    CheckConstraint("order_intent_allowed = false", name="order_intent_false"),
    CheckConstraint("paper_order_allowed = false", name="paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="oms_draft_false"),
    CheckConstraint("rollback_execution_allowed = false", name="rollback_execution_false"),
)


class KisCandidateDailyMonitoringSummaryRecord(Base):
    __tablename__ = "kis_candidate_daily_monitoring_summaries"
    __table_args__ = (
        CheckConstraint(
            "run_mode IN ('PLAN', 'EXECUTE')", name="monitoring_run_mode_valid"
        ),
        CheckConstraint(
            "monitoring_status IN ('MONITORING_PLANNED', 'MONITORING_OK', "
            "'MONITORING_BREACH_FLAGGED', 'MONITORING_ATTENTION')",
            name="monitoring_status_valid",
        ),
        CheckConstraint("network_calls = 0", name="monitoring_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    summary_id: Mapped[str] = mapped_column(
        String(120), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    run_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    monitoring_status: Mapped[str] = mapped_column(String(40), nullable=False)
    activation_transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shadow_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    plan_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    plan_end_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    expected_day_count: Mapped[int] = mapped_column(Integer, nullable=False)
    planned_count: Mapped[int] = mapped_column(Integer, nullable=False)
    captured_count: Mapped[int] = mapped_column(Integer, nullable=False)
    breach_count: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped_duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_count: Mapped[int] = mapped_column(Integer, nullable=False)
    shadow_inactive_count: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False)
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
    kis_path_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_application_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    adopted_ranking_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    order_intent_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    paper_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_draft_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateDailyMonitoringEntryRecord(Base):
    __tablename__ = "kis_candidate_daily_monitoring_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PLANNED', 'CAPTURED', 'BREACH_FLAGGED', 'SKIPPED_DUPLICATE', "
            "'MISSING', 'SHADOW_INACTIVE', 'FAILED')",
            name="monitoring_entry_status_valid",
        ),
        UniqueConstraint("summary_id", "as_of_date", name="monitoring_entry_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    summary_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_daily_monitoring_summaries.summary_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    capture_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comparison_report_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comparison_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    legacy_capture_source: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reason_code: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    entry_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateDailyMonitoringIncidentRecord(Base):
    __tablename__ = "kis_candidate_daily_monitoring_incidents"
    __table_args__ = (
        CheckConstraint(
            "incident_type IN ('BREACH_FLAGGED', 'MISSING', 'FAILED', 'SHADOW_INACTIVE')",
            name="monitoring_incident_type_valid",
        ),
        UniqueConstraint("summary_id", "as_of_date", name="monitoring_incident_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    summary_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_daily_monitoring_summaries.summary_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    incident_type: Mapped[str] = mapped_column(String(30), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    capture_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comparison_report_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    incident_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateDailyMonitoringReviewRecord(Base):
    __tablename__ = "kis_candidate_daily_monitoring_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'ESCALATE', 'DISMISS')",
            name="monitoring_review_decision_valid",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    summary_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_daily_monitoring_summaries.summary_id",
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


class KisCandidateDailyMonitoringRollbackCandidateRecord(Base):
    __tablename__ = "kis_candidate_daily_monitoring_rollback_candidates"
    __table_args__ = (
        CheckConstraint(
            "proposed_action = 'REQUEST_ROLLBACK'",
            name="monitoring_rollback_action_valid",
        ),
        CheckConstraint(
            "trigger_monitoring_status IN ('MONITORING_BREACH_FLAGGED', "
            "'MONITORING_ATTENTION')",
            name="monitoring_rollback_trigger_valid",
        ),
        CheckConstraint(
            "rollback_execution_allowed = false", name="rollback_candidate_execution_false"
        ),
        CheckConstraint(
            "ranking_replacement_allowed = false", name="rollback_candidate_ranking_false"
        ),
        CheckConstraint(
            "candidate_selection_replacement_allowed = false",
            name="rollback_candidate_selection_false",
        ),
        CheckConstraint("executed = false", name="rollback_candidate_executed_false"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    summary_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_daily_monitoring_summaries.summary_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    activation_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    escalation_review_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    trigger_monitoring_status: Mapped[str] = mapped_column(String(40), nullable=False)
    breach_count: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_count: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    shadow_inactive_count: Mapped[int] = mapped_column(Integer, nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
