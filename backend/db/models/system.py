from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from zoneinfo import ZoneInfo
from backend.db.base import Base

def _now_kst() -> datetime:
    return datetime.now(ZoneInfo("Asia/Seoul"))

class SystemHealth(Base):
    __tablename__ = "system_health"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now_kst)
    process_status: Mapped[str] = mapped_column(String(20), nullable=False)
    db_status: Mapped[str] = mapped_column(String(20), nullable=False)
    api_status: Mapped[str] = mapped_column(String(20), nullable=False)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ReconciliationCheckpoint(Base):
    __tablename__ = "reconciliation_checkpoints"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RUNNING', 'CLEAN', 'MISMATCH', 'ERROR')",
            name="reconciliation_status",
        ),
        CheckConstraint(
            "mismatched_symbol_count >= 0",
            name="reconciliation_symbol_count_nonnegative",
        ),
        CheckConstraint(
            "mismatched_order_count >= 0",
            name="reconciliation_order_count_nonnegative",
        ),
        Index(
            "ix_reconciliation_checkpoints_authoritative_started_at",
            "is_authoritative",
            "started_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    checkpoint_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    is_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    trading_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    broker_environment: Mapped[str] = mapped_column(String(20), nullable=False)
    broker_name: Mapped[str] = mapped_column(String(30), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    mismatched_symbol_count: Mapped[int] = mapped_column(Integer, nullable=False)
    mismatched_order_count: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class SafetyLatch(Base):
    __tablename__ = "safety_latches"
    __table_args__ = (
        CheckConstraint(
            "state IN ('NORMAL', 'TRIPPED')",
            name="safety_latches_state_valid",
        ),
        CheckConstraint(
            "latch_type IN ('kill_switch', 'emergency_stop')",
            name="safety_latches_type_valid",
        ),
        UniqueConstraint("latch_type", name="uq_safety_latches_latch_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    latch_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="NORMAL")
    tripped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tripped_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reset_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reset_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst, onupdate=_now_kst, nullable=False)


@event.listens_for(SafetyLatch.__table__, "after_create")
def _seed_safety_latches(target, connection, **_kwargs) -> None:
    """Keep metadata-created test/dev schemas aligned with migration 007."""
    now = _now_kst()
    connection.execute(
        target.insert(),
        [
            {
                "latch_type": "kill_switch",
                "state": "NORMAL",
                "version": 1,
                "created_at": now,
                "updated_at": now,
            },
            {
                "latch_type": "emergency_stop",
                "state": "NORMAL",
                "version": 1,
                "created_at": now,
                "updated_at": now,
            },
        ],
    )
