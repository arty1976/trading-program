"""Durable, append-only P6C paper-trading persistence tables."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class PaperSession(Base):
    __tablename__ = "paper_sessions"
    __table_args__ = (
        CheckConstraint(
            "status = 'PERSISTED'",
            name="paper_sessions_status_valid",
        ),
        CheckConstraint(
            "network_calls = 0",
            name="paper_sessions_network_calls_zero",
        ),
        CheckConstraint(
            "oms_submit_attempted = false",
            name="paper_sessions_oms_submit_false",
        ),
        Index("ix_paper_sessions_as_of_persisted", "as_of_date", "persisted_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_session_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    ledger_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    ledger_header: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    pnl_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    ledger_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    pnl_output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reconciliation_output_fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    session_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    persisted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class PaperOrderRecord(Base):
    __tablename__ = "paper_orders"
    __table_args__ = (
        CheckConstraint(
            "event_sequence > 0",
            name="paper_orders_event_sequence_positive",
        ),
        CheckConstraint(
            "requested_quantity > 0",
            name="paper_orders_requested_quantity_positive",
        ),
        CheckConstraint(
            "filled_quantity >= 0 AND remaining_quantity >= 0",
            name="paper_orders_quantities_nonnegative",
        ),
        CheckConstraint(
            "status IN ('CREATED', 'ACTIVE', 'PARTIALLY_FILLED', 'FILLED', "
            "'CANCELLED', 'EXPIRED')",
            name="paper_orders_status_valid",
        ),
        UniqueConstraint(
            "paper_session_id",
            "event_sequence",
            name="uq_paper_orders_session_event_sequence",
        ),
        Index("ix_paper_orders_session_symbol", "paper_session_id", "symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_session_id: Mapped[str] = mapped_column(
        ForeignKey("paper_sessions.paper_session_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    paper_order_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    requested_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    filled_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    record_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    order_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class SimulatedFillRecord(Base):
    __tablename__ = "simulated_fills"
    __table_args__ = (
        CheckConstraint(
            "event_sequence > 0 AND fill_sequence > 0",
            name="simulated_fills_sequences_positive",
        ),
        CheckConstraint(
            "quantity > 0",
            name="simulated_fills_quantity_positive",
        ),
        UniqueConstraint(
            "paper_session_id",
            "event_sequence",
            name="uq_simulated_fills_session_event_sequence",
        ),
        UniqueConstraint(
            "paper_session_id",
            "paper_order_id",
            "fill_sequence",
            name="uq_simulated_fills_session_order_sequence",
        ),
        Index(
            "ix_simulated_fills_session_filled_at",
            "paper_session_id",
            "filled_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_session_id: Mapped[str] = mapped_column(
        ForeignKey("paper_sessions.paper_session_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    simulated_fill_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    paper_order_id: Mapped[str] = mapped_column(
        ForeignKey("paper_orders.paper_order_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    fill_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    record_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    fill_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    filled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class PaperCashLedgerEntry(Base):
    __tablename__ = "paper_cash_ledger"
    __table_args__ = (
        CheckConstraint(
            "event_sequence >= 0",
            name="paper_cash_ledger_event_sequence_nonnegative",
        ),
        CheckConstraint(
            "event_type IN ('OPENING', 'FILL')",
            name="paper_cash_ledger_event_type_valid",
        ),
        CheckConstraint(
            "balance_krw >= 0",
            name="paper_cash_ledger_balance_nonnegative",
        ),
        UniqueConstraint(
            "paper_session_id",
            "event_sequence",
            name="uq_paper_cash_ledger_session_event_sequence",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_session_id: Mapped[str] = mapped_column(
        ForeignKey("paper_sessions.paper_session_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    simulated_fill_id: Mapped[str | None] = mapped_column(
        ForeignKey("simulated_fills.simulated_fill_id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
        index=True,
    )
    delta_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    balance_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    record_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class PaperPositionLedgerEntry(Base):
    __tablename__ = "paper_position_ledger"
    __table_args__ = (
        CheckConstraint(
            "snapshot_stage IN ('OPENING', 'FINAL')",
            name="paper_position_ledger_stage_valid",
        ),
        CheckConstraint(
            "quantity >= 0",
            name="paper_position_ledger_quantity_nonnegative",
        ),
        CheckConstraint(
            "average_cost_krw >= 0 AND mark_price_krw >= 0 "
            "AND market_value_krw >= 0",
            name="paper_position_ledger_values_nonnegative",
        ),
        UniqueConstraint(
            "paper_session_id",
            "snapshot_stage",
            "symbol",
            name="uq_paper_position_ledger_session_stage_symbol",
        ),
        Index(
            "ix_paper_position_ledger_session_stage",
            "paper_session_id",
            "snapshot_stage",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_session_id: Mapped[str] = mapped_column(
        ForeignKey("paper_sessions.paper_session_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    snapshot_stage: Mapped[str] = mapped_column(String(20), nullable=False)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    average_cost_krw: Mapped[Decimal] = mapped_column(
        Numeric(30, 8), nullable=False
    )
    mark_price_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    market_value_krw: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    record_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    position_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class PaperReconciliationRun(Base):
    __tablename__ = "paper_reconciliation_runs"
    __table_args__ = (
        CheckConstraint(
            "status = 'PASS'",
            name="paper_reconciliation_runs_status_pass",
        ),
        CheckConstraint(
            "network_calls = 0",
            name="paper_reconciliation_runs_network_calls_zero",
        ),
        CheckConstraint(
            "oms_submit_attempted = false",
            name="paper_reconciliation_runs_oms_submit_false",
        ),
        Index(
            "ix_paper_reconciliation_runs_session_created",
            "paper_session_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_session_id: Mapped[str] = mapped_column(
        ForeignKey("paper_sessions.paper_session_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reconciliation_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    invariant_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    persisted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
