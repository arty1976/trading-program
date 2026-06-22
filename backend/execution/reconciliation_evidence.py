"""Persisted reconciliation evidence used by the live-auto release gate."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import DatabaseRestoreEvent, ReconciliationCheckpoint
from backend.db.session import get_session
from backend.trading.trading_modes import TradingMode


KST = ZoneInfo("Asia/Seoul")
SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class ReconciliationCheckpointStatus(StrEnum):
    RUNNING = "RUNNING"
    CLEAN = "CLEAN"
    MISMATCH = "MISMATCH"
    ERROR = "ERROR"


async def start_reconciliation_checkpoint(
    *,
    trading_mode: str,
    broker_environment: str,
    broker_name: str = "KIS",
    now: datetime | None = None,
) -> str:
    """Create a non-clean marker before any authoritative broker comparison."""
    started_at = _as_kst(now or datetime.now(KST))
    checkpoint_id = f"REC-{uuid4().hex}"
    record = ReconciliationCheckpoint(
        checkpoint_id=checkpoint_id,
        status=ReconciliationCheckpointStatus.RUNNING,
        is_authoritative=True,
        trading_mode=trading_mode,
        broker_environment=broker_environment,
        broker_name=broker_name,
        started_at=started_at,
        completed_at=None,
        valid_until=None,
        mismatched_symbol_count=0,
        mismatched_order_count=0,
        reason_code="RECONCILIATION_STARTED",
        details=None,
    )
    async with get_session() as session:
        session.add(record)
        await session.commit()
    return checkpoint_id


async def complete_reconciliation_checkpoint(
    checkpoint_id: str,
    *,
    status: ReconciliationCheckpointStatus,
    mismatched_symbols: list[str],
    mismatched_orders: list[str],
    reason_code: str,
    max_age_seconds: int,
    now: datetime | None = None,
) -> None:
    """Close a RUNNING checkpoint without storing exception text or credentials."""
    completed_at = _as_kst(now or datetime.now(KST))
    async with get_session() as session:
        result = await session.execute(
            select(ReconciliationCheckpoint)
            .where(ReconciliationCheckpoint.checkpoint_id == checkpoint_id)
            .with_for_update()
        )
        record = result.scalar_one_or_none()
        if record is None:
            raise RuntimeError("Reconciliation checkpoint is missing")

        record.status = status
        record.completed_at = completed_at
        record.valid_until = (
            completed_at + timedelta(seconds=max_age_seconds)
            if status == ReconciliationCheckpointStatus.CLEAN
            else completed_at
        )
        record.mismatched_symbol_count = len(mismatched_symbols)
        record.mismatched_order_count = len(mismatched_orders)
        record.reason_code = reason_code
        record.details = {
            "mismatched_symbols": sorted(set(mismatched_symbols)),
            "mismatched_orders": sorted(set(mismatched_orders)),
        }
        await session.commit()


async def has_unresolved_reconciliation_evidence(
    *,
    settings: Any,
    now: datetime | None = None,
    session_provider: SessionProvider | None = None,
) -> bool:
    """Return True unless the latest authoritative checkpoint is fresh and clean."""
    checked_at = _as_kst(now or datetime.now(KST))
    provider = session_provider or get_session
    async with provider() as session:
        result = await session.execute(
            select(ReconciliationCheckpoint)
            .where(
                ReconciliationCheckpoint.is_authoritative.is_(True),
                ReconciliationCheckpoint.trading_mode == TradingMode.LIVE_AUTO,
                ReconciliationCheckpoint.broker_environment == "real",
            )
            .order_by(
                ReconciliationCheckpoint.started_at.desc(),
                ReconciliationCheckpoint.id.desc(),
            )
            .limit(1)
        )
        record = result.scalar_one_or_none()
        restore_result = await session.execute(
            select(DatabaseRestoreEvent)
            .order_by(
                DatabaseRestoreEvent.restored_at.desc(),
                DatabaseRestoreEvent.id.desc(),
            )
            .limit(1)
        )
        restore_event = restore_result.scalar_one_or_none()

    if record is None or record.status != ReconciliationCheckpointStatus.CLEAN:
        return True
    if record.completed_at is None or record.valid_until is None:
        return True
    if record.mismatched_symbol_count != 0 or record.mismatched_order_count != 0:
        return True

    completed_at = _as_kst(record.completed_at)
    valid_until = _as_kst(record.valid_until)
    if (
        restore_event is not None
        and completed_at <= _as_kst(restore_event.restored_at)
    ):
        return True
    max_age_seconds = int(settings.LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS)
    if completed_at > checked_at:
        return True
    if valid_until <= checked_at:
        return True
    return checked_at - completed_at > timedelta(seconds=max_age_seconds)


async def has_pending_post_restore_reconciliation(
    *,
    session_provider: SessionProvider | None = None,
) -> bool:
    """Return True only when a restore marker lacks a later authoritative CLEAN check."""
    provider = session_provider or get_session
    async with provider() as session:
        restore_result = await session.execute(
            select(DatabaseRestoreEvent)
            .order_by(
                DatabaseRestoreEvent.restored_at.desc(),
                DatabaseRestoreEvent.id.desc(),
            )
            .limit(1)
        )
        restore_event = restore_result.scalar_one_or_none()
        if restore_event is None:
            return False

        checkpoint_result = await session.execute(
            select(ReconciliationCheckpoint)
            .where(
                ReconciliationCheckpoint.is_authoritative.is_(True),
                ReconciliationCheckpoint.trading_mode == TradingMode.LIVE_AUTO,
                ReconciliationCheckpoint.broker_environment == "real",
            )
            .order_by(
                ReconciliationCheckpoint.started_at.desc(),
                ReconciliationCheckpoint.id.desc(),
            )
            .limit(1)
        )
        checkpoint = checkpoint_result.scalar_one_or_none()

    if checkpoint is None or checkpoint.status != ReconciliationCheckpointStatus.CLEAN:
        return True
    if checkpoint.completed_at is None:
        return True
    if checkpoint.mismatched_symbol_count != 0 or checkpoint.mismatched_order_count != 0:
        return True
    return _as_kst(checkpoint.completed_at) <= _as_kst(restore_event.restored_at)


def is_authoritative_live_auto_reconciliation(settings: Any) -> bool:
    return bool(
        getattr(settings, "TRADING_MODE", None) == TradingMode.LIVE_AUTO
        and getattr(settings, "KIS_ENV", None) == "real"
    )


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
