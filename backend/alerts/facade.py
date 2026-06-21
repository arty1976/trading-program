"""Low-coupling facade for safety components to enqueue operational alerts."""

from __future__ import annotations

from typing import Any

from backend.alerts.alert_models import AlertPayload, AlertSeverity
from backend.alerts.alert_outbox import AlertOutboxService, AlertPersistenceError
from backend.logging_utils import get_logger

logger = get_logger("alerts.facade")
LIVE_MODES = {"live_approval", "live_auto"}


async def enqueue_operational_alert(
    *,
    event_type: str,
    severity: AlertSeverity | str,
    title: str,
    message: str,
    symbol: str | None = None,
    trading_mode: str | None = None,
    run_id: str | None = None,
    strategy_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedupe_key: str | None = None,
    details: dict[str, Any] | None = None,
    require_persistence_in_live: bool = False,
    outbox_service: AlertOutboxService | None = None,
):
    payload = AlertPayload(
        event_type=event_type,
        severity=severity,
        title=title,
        message=message,
        symbol=symbol,
        trading_mode=trading_mode,
        run_id=run_id,
        strategy_id=strategy_id,
        entity_type=entity_type,
        entity_id=entity_id,
        dedupe_key=dedupe_key,
        details=details or {},
    )
    service = outbox_service or AlertOutboxService()
    try:
        return await service.enqueue_alert(payload)
    except AlertPersistenceError:
        is_live = str(payload.trading_mode) in LIVE_MODES
        if is_live and (
            payload.severity is AlertSeverity.CRITICAL
            or require_persistence_in_live
        ):
            raise
        logger.error("Operational alert could not be persisted")
        return None


async def ensure_alert_delivery_ready(
    trading_mode: str | None,
    *,
    outbox_service: AlertOutboxService | None = None,
) -> None:
    service = outbox_service or AlertOutboxService()
    await service.assert_live_delivery_ready(trading_mode)
