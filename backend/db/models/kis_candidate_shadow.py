"""P8O candidate shadow validation persistence and rollout review rows."""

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
)


class KisCandidateShadowValidationRecord(Base):
    __tablename__ = "kis_candidate_shadow_validations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SHADOW_VALIDATED','LEGACY_USED','NOT_READY','FAIL')",
            name="status_valid",
        ),
        CheckConstraint("network_calls = 0", name="network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shadow_validation_id: Mapped[str] = mapped_column(
        String(120), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    candidate_evidence_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    changed_symbol_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    top_n: Mapped[int] = mapped_column(Integer, nullable=False)
    top_n_overlap_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    top_n_overlap_ratio: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_abs_score_delta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_abs_rank_delta: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mean_abs_score_delta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    mean_abs_rank_delta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sector_shift_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    legacy_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    adopted_output_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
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


class KisCandidateShadowRowRecord(Base):
    __tablename__ = "kis_candidate_shadow_rows"
    __table_args__ = (
        CheckConstraint(
            "movement IN ('PROMOTED','DEMOTED','UNCHANGED','NEW_TOP_N',"
            "'DROPPED_FROM_TOP_N','UNKNOWN')",
            name="movement_valid",
        ),
        UniqueConstraint(
            "shadow_validation_id", "symbol", name="shadow_validation_symbol_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shadow_validation_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_shadow_validations.shadow_validation_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    symbol: Mapped[str] = mapped_column(String(12), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    legacy_score: Mapped[str] = mapped_column(String(40), nullable=False)
    adopted_score: Mapped[str | None] = mapped_column(String(40), nullable=True)
    score_delta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    legacy_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    adopted_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_delta: Mapped[int | None] = mapped_column(Integer, nullable=True)
    legacy_in_top_n: Mapped[bool] = mapped_column(Boolean, nullable=False)
    adopted_in_top_n: Mapped[bool] = mapped_column(Boolean, nullable=False)
    movement: Mapped[str] = mapped_column(String(32), nullable=False)
    row_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateShadowSectorShiftRecord(Base):
    __tablename__ = "kis_candidate_shadow_sector_shifts"
    __table_args__ = (
        UniqueConstraint(
            "shadow_validation_id", "sector", name="shadow_validation_sector_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shadow_validation_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_shadow_validations.shadow_validation_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    sector: Mapped[str] = mapped_column(String(80), nullable=False)
    legacy_top_n_count: Mapped[int] = mapped_column(Integer, nullable=False)
    adopted_top_n_count: Mapped[int] = mapped_column(Integer, nullable=False)
    count_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    shift_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisCandidateShadowReviewRecord(Base):
    __tablename__ = "kis_candidate_shadow_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED','REJECTED')", name="decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    shadow_validation_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_candidate_shadow_validations.shadow_validation_id",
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
