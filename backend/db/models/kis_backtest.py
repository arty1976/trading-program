"""P8I durable backtest result and walk-forward evidence / review rows."""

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


def _false_columns() -> tuple[tuple[str, str], ...]:
    return (
        ("virtual_execution_allowed", "virtual_execution_false"),
        ("order_submission_allowed", "order_submission_false"),
        ("hashkey_allowed", "hashkey_allowed_false"),
        ("signing_allowed", "signing_allowed_false"),
        ("cash_order_allowed", "cash_order_allowed_false"),
        ("oms_submit_allowed", "oms_submit_allowed_false"),
        ("submitted", "submitted_false"),
        ("order_endpoint_called", "order_endpoint_false"),
        ("signing_endpoint_called", "signing_endpoint_false"),
        ("cash_order_endpoint_called", "cash_order_endpoint_false"),
        ("oms_submit_attempted", "oms_submit_false"),
        ("live_auto_enabled", "live_auto_false"),
        ("kis_real_order_enabled", "kis_real_order_false"),
    )


class KisBacktestResultRecord(Base):
    __tablename__ = "kis_backtest_results"
    __table_args__ = (
        CheckConstraint("status IN ('COMPLETED', 'FAIL')", name="status_valid"),
        CheckConstraint("network_calls = 0", name="network_calls_zero"),
        *[
            CheckConstraint(f"{column} = false", name=name)
            for column, name in _false_columns()
        ],
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    backtest_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    data_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    total_return_pct: Mapped[str] = mapped_column(String(40), nullable=False)
    cagr: Mapped[str] = mapped_column(String(40), nullable=False)
    sharpe: Mapped[str] = mapped_column(String(40), nullable=False)
    sortino: Mapped[str] = mapped_column(String(40), nullable=False)
    max_drawdown: Mapped[str] = mapped_column(String(40), nullable=False)
    win_rate: Mapped[str] = mapped_column(String(40), nullable=False)
    turnover: Mapped[str] = mapped_column(String(40), nullable=False)
    factor_ic: Mapped[str] = mapped_column(String(40), nullable=False)
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False)
    result_json: Mapped[dict] = mapped_column(JSON, nullable=False)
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisWalkForwardEvidenceRecord(Base):
    __tablename__ = "kis_walkforward_evidences"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ROBUST', 'FRAGILE', 'FAIL')", name="status_valid"
        ),
        CheckConstraint(
            "split_mode IN ('ROLLING', 'ANCHORED')", name="split_mode_valid"
        ),
        CheckConstraint("network_calls = 0", name="network_calls_zero"),
        *[
            CheckConstraint(f"{column} = false", name=name)
            for column, name in _false_columns()
        ],
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    walkforward_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    split_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    dataset_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    valid_split_count: Mapped[int] = mapped_column(Integer, nullable=False)
    mean_oos_sharpe: Mapped[str] = mapped_column(String(40), nullable=False)
    oos_positive_split_ratio: Mapped[str] = mapped_column(String(40), nullable=False)
    mean_sharpe_degradation_pct: Mapped[str] = mapped_column(String(40), nullable=False)
    fragile_axis_count: Mapped[int] = mapped_column(Integer, nullable=False)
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


class KisWalkForwardSplitRecord(Base):
    __tablename__ = "kis_walkforward_splits"
    __table_args__ = (
        UniqueConstraint("walkforward_id", "split_index", name="split_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    walkforward_id: Mapped[str] = mapped_column(
        ForeignKey("kis_walkforward_evidences.walkforward_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    split_index: Mapped[int] = mapped_column(Integer, nullable=False)
    train_start: Mapped[date] = mapped_column(Date, nullable=False)
    train_end: Mapped[date] = mapped_column(Date, nullable=False)
    test_start: Mapped[date] = mapped_column(Date, nullable=False)
    test_end: Mapped[date] = mapped_column(Date, nullable=False)
    train_result_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    test_result_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    is_sharpe: Mapped[str] = mapped_column(String(40), nullable=False)
    oos_sharpe: Mapped[str] = mapped_column(String(40), nullable=False)
    sharpe_degradation_pct: Mapped[str] = mapped_column(String(40), nullable=False)
    oos_positive: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisWalkForwardSensitivityAxisRecord(Base):
    __tablename__ = "kis_walkforward_sensitivity_axes"
    __table_args__ = (
        UniqueConstraint("walkforward_id", "parameter_name", name="axis_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    walkforward_id: Mapped[str] = mapped_column(
        ForeignKey("kis_walkforward_evidences.walkforward_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    parameter_name: Mapped[str] = mapped_column(String(60), nullable=False)
    fragile: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fragile_reason: Mapped[str] = mapped_column(String(120), nullable=False)
    sharpe_range: Mapped[str] = mapped_column(String(40), nullable=False)
    total_return_range: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisWalkForwardReviewRecord(Base):
    __tablename__ = "kis_walkforward_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED')", name="decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    walkforward_id: Mapped[str] = mapped_column(
        ForeignKey("kis_walkforward_evidences.walkforward_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
