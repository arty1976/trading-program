"""P8L factor comparison, review, adoption, and revocation rows."""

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


class KisFactorComparisonRecord(Base):
    __tablename__ = "kis_factor_comparisons"
    __table_args__ = (
        CheckConstraint(
            "status IN ('IMPROVED', 'NOT_IMPROVED', 'FAIL')", name="status_valid"
        ),
        CheckConstraint("network_calls = 0", name="network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    comparison_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    baseline_policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    improved_policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    seed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    improved_seed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    improved_seed_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    mean_oos_sharpe_delta: Mapped[str] = mapped_column(String(40), nullable=False)
    mean_rank_ic_delta: Mapped[str] = mapped_column(String(40), nullable=False)
    improved_policy_json: Mapped[dict] = mapped_column(JSON, nullable=False)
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


class KisFactorComparisonSeedResultRecord(Base):
    __tablename__ = "kis_factor_comparison_seed_results"
    __table_args__ = (
        UniqueConstraint("comparison_id", "seed", name="comparison_seed_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    comparison_id: Mapped[str] = mapped_column(
        ForeignKey("kis_factor_comparisons.comparison_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    dataset_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    baseline_walkforward_id: Mapped[str] = mapped_column(String(64), nullable=False)
    improved_walkforward_id: Mapped[str] = mapped_column(String(64), nullable=False)
    oos_sharpe_delta: Mapped[str] = mapped_column(String(40), nullable=False)
    rank_ic_delta: Mapped[str] = mapped_column(String(40), nullable=False)
    baseline_oos_positive_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    improved_oos_positive_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    baseline_fragile_axis_count: Mapped[int] = mapped_column(Integer, nullable=False)
    improved_fragile_axis_count: Mapped[int] = mapped_column(Integer, nullable=False)
    improved: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisFactorComparisonFactorIcRecord(Base):
    __tablename__ = "kis_factor_comparison_factor_ic"
    __table_args__ = (
        UniqueConstraint("comparison_id", "factor_name", name="comparison_factor_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    comparison_id: Mapped[str] = mapped_column(
        ForeignKey("kis_factor_comparisons.comparison_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    factor_name: Mapped[str] = mapped_column(String(60), nullable=False)
    mean_rank_ic: Mapped[str] = mapped_column(String(40), nullable=False)
    baseline_weight: Mapped[str] = mapped_column(String(40), nullable=False)
    improved_weight: Mapped[str] = mapped_column(String(40), nullable=False)
    valid_days: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisFactorComparisonReviewRecord(Base):
    __tablename__ = "kis_factor_comparison_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    comparison_id: Mapped[str] = mapped_column(
        ForeignKey("kis_factor_comparisons.comparison_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisFactorScoringAdoptionRecord(Base):
    __tablename__ = "kis_factor_scoring_adoptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    adoption_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    comparison_id: Mapped[str] = mapped_column(
        ForeignKey("kis_factor_comparisons.comparison_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    policy_version: Mapped[str] = mapped_column(String(120), nullable=False)
    policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    adopted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisFactorScoringAdoptionRevocationRecord(Base):
    __tablename__ = "kis_factor_scoring_adoption_revocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    revocation_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    adoption_id: Mapped[str] = mapped_column(
        ForeignKey("kis_factor_scoring_adoptions.adoption_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
