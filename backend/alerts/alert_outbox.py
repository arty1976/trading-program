"""Persistence operations for the durable alert outbox."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.alerts.alert_models import (
    AlertChannel,
    AlertPayload,
    AlertSeverity,
    AlertStatus,
    sanitize_alert_text,
)
from backend.db.models.system import AlertOutbox

KST = ZoneInfo("Asia/Seoul")
LIVE_MODES = {"live_approval", "live_auto"}
SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class AlertError(RuntimeError):
    """Base operational alert error."""


class AlertPersistenceError(AlertError):
    """Raised when authoritative alert state cannot be persisted or read."""


class AlertDeliveryBlockedError(AlertError):
    """Raised when exhausted critical alerts make live delivery unready."""


class AlertOutboxService:
    def __init__(
        self,
        session_provider: SessionProvider | None = None,
        *,
        settings: Any | None = None,
    ) -> None:
        self._session_provider = session_provider
        if settings is None:
            from backend.config import get_settings

            settings = get_settings()
        self.settings = settings

    def _session(self) -> AbstractAsyncContextManager[AsyncSession]:
        if self._session_provider is not None:
            return self._session_provider()
        from backend.db.session import get_session

        return get_session()

    async def enqueue_alert(self, payload: AlertPayload) -> AlertOutbox:
        now = datetime.now(KST)
        max_attempts = int(getattr(self.settings, "TELEGRAM_ALERT_MAX_RETRIES", 3))
        dedupe_window = int(
            getattr(self.settings, "TELEGRAM_ALERT_DEDUPE_WINDOW_SECONDS", 60)
        )
        try:
            async with self._session() as session:
                suppressed = False
                if payload.dedupe_key and dedupe_window > 0:
                    suppressed = await self._has_recent_duplicate(
                        session,
                        payload.dedupe_key,
                        now - timedelta(seconds=dedupe_window),
                    )
                record = AlertOutbox(
                    alert_id=f"ALT_{now:%Y%m%d%H%M%S}_{uuid.uuid4().hex[:12].upper()}",
                    severity=payload.severity.value,
                    event_type=payload.event_type,
                    status=(
                        AlertStatus.SUPPRESSED.value
                        if suppressed
                        else AlertStatus.PENDING.value
                    ),
                    channel=AlertChannel.TELEGRAM.value,
                    title=payload.title,
                    message=payload.message,
                    symbol=payload.symbol,
                    trading_mode=payload.trading_mode,
                    run_id=payload.run_id,
                    strategy_id=payload.strategy_id,
                    entity_type=payload.entity_type,
                    entity_id=payload.entity_id,
                    dedupe_key=payload.dedupe_key,
                    attempts=0,
                    max_attempts=max_attempts,
                    next_attempt_at=None if suppressed else now,
                    details=payload.details,
                    created_at=now,
                    updated_at=now,
                )
                session.add(record)
                await session.flush()
                return record
        except Exception as exc:
            raise AlertPersistenceError("Alert outbox persistence failed") from exc

    async def mark_sent(self, alert_id: str) -> AlertOutbox:
        now = datetime.now(KST)
        try:
            async with self._session() as session:
                record = await self._locked_record(session, alert_id)
                record.attempts += 1
                record.status = AlertStatus.SENT.value
                record.sent_at = now
                record.next_attempt_at = None
                record.last_error = None
                record.updated_at = now
                await session.flush()
                return record
        except AlertPersistenceError:
            raise
        except Exception as exc:
            raise AlertPersistenceError("Alert sent state could not be persisted") from exc

    async def mark_failed(
        self,
        alert_id: str,
        error: Any,
        *,
        next_attempt_at: datetime | None = None,
    ) -> AlertOutbox:
        now = datetime.now(KST)
        try:
            async with self._session() as session:
                record = await self._locked_record(session, alert_id)
                record.attempts += 1
                record.status = AlertStatus.FAILED.value
                record.last_error = sanitize_alert_text(error)
                record.next_attempt_at = (
                    next_attempt_at if record.attempts < record.max_attempts else None
                )
                record.updated_at = now
                await session.flush()
                return record
        except AlertPersistenceError:
            raise
        except Exception as exc:
            raise AlertPersistenceError("Alert failure state could not be persisted") from exc

    async def list_pending_alerts(self, limit: int = 100) -> list[AlertOutbox]:
        return await self._list_by_status(AlertStatus.PENDING, limit=limit)

    async def list_failed_alerts(self, limit: int = 100) -> list[AlertOutbox]:
        return await self._list_by_status(AlertStatus.FAILED, limit=limit)

    async def list_delivery_candidates(self, limit: int = 100) -> list[AlertOutbox]:
        now = datetime.now(KST)
        try:
            async with self._session() as session:
                result = await session.execute(
                    select(AlertOutbox)
                    .where(
                        AlertOutbox.status.in_((AlertStatus.PENDING.value, AlertStatus.FAILED.value)),
                        AlertOutbox.attempts < AlertOutbox.max_attempts,
                        or_(
                            AlertOutbox.next_attempt_at.is_(None),
                            AlertOutbox.next_attempt_at <= now,
                        ),
                    )
                    .order_by(AlertOutbox.created_at, AlertOutbox.id)
                    .limit(self._validated_limit(limit))
                )
                return list(result.scalars())
        except Exception as exc:
            raise AlertPersistenceError("Alert delivery candidates could not be read") from exc

    async def suppress_duplicate(self, dedupe_key: str, window_seconds: int) -> bool:
        if not dedupe_key or window_seconds <= 0:
            return False
        now = datetime.now(KST)
        try:
            async with self._session() as session:
                return await self._has_recent_duplicate(
                    session,
                    sanitize_alert_text(dedupe_key),
                    now - timedelta(seconds=window_seconds),
                )
        except Exception as exc:
            raise AlertPersistenceError("Alert duplicate state could not be read") from exc

    async def assert_live_delivery_ready(self, trading_mode: str | None) -> None:
        if str(trading_mode) not in LIVE_MODES:
            return
        try:
            async with self._session() as session:
                result = await session.execute(
                    select(AlertOutbox.id)
                    .where(
                        AlertOutbox.severity == AlertSeverity.CRITICAL.value,
                        AlertOutbox.status == AlertStatus.FAILED.value,
                    )
                    .limit(1)
                )
                if result.scalar_one_or_none() is not None:
                    raise AlertDeliveryBlockedError(
                        "Critical alert delivery has failed; live trading is blocked"
                    )
        except AlertDeliveryBlockedError:
            raise
        except Exception as exc:
            raise AlertPersistenceError("Alert delivery readiness could not be read") from exc

    async def _list_by_status(
        self,
        status: AlertStatus,
        *,
        limit: int,
    ) -> list[AlertOutbox]:
        try:
            async with self._session() as session:
                result = await session.execute(
                    select(AlertOutbox)
                    .where(AlertOutbox.status == status.value)
                    .order_by(AlertOutbox.created_at, AlertOutbox.id)
                    .limit(self._validated_limit(limit))
                )
                return list(result.scalars())
        except Exception as exc:
            raise AlertPersistenceError("Alert outbox records could not be read") from exc

    @staticmethod
    async def _has_recent_duplicate(
        session: AsyncSession,
        dedupe_key: str,
        earliest: datetime,
    ) -> bool:
        result = await session.execute(
            select(AlertOutbox.id)
            .where(
                AlertOutbox.dedupe_key == dedupe_key,
                AlertOutbox.status != AlertStatus.SUPPRESSED.value,
                AlertOutbox.created_at >= earliest,
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def _locked_record(session: AsyncSession, alert_id: str) -> AlertOutbox:
        result = await session.execute(
            select(AlertOutbox)
            .where(AlertOutbox.alert_id == alert_id)
            .with_for_update()
        )
        record = result.scalar_one_or_none()
        if record is None:
            raise AlertPersistenceError("Alert outbox record was not found")
        return record

    @staticmethod
    def _validated_limit(limit: int) -> int:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        return limit


def payload_from_record(record: AlertOutbox) -> AlertPayload:
    return AlertPayload(
        event_type=record.event_type,
        severity=record.severity,
        title=record.title,
        message=record.message,
        symbol=record.symbol,
        trading_mode=record.trading_mode,
        run_id=record.run_id,
        strategy_id=record.strategy_id,
        entity_type=record.entity_type,
        entity_id=record.entity_id,
        dedupe_key=record.dedupe_key,
        details=record.details or {},
    )
