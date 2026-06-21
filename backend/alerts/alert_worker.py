"""One-shot retry worker for the operational alert outbox."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from backend.alerts.alert_models import sanitize_alert_text
from backend.alerts.alert_outbox import AlertOutboxService, payload_from_record

KST = ZoneInfo("Asia/Seoul")


class AlertWorkerSummary(BaseModel):
    selected: int = 0
    attempted: int = 0
    sent: int = 0
    failed: int = 0


async def process_pending_alerts(
    transport: Any,
    *,
    limit: int = 100,
    outbox_service: AlertOutboxService | None = None,
) -> AlertWorkerSummary:
    service = outbox_service or AlertOutboxService()
    candidates = await service.list_delivery_candidates(limit=limit)
    summary = AlertWorkerSummary(selected=len(candidates))

    for record in candidates:
        summary.attempted += 1
        try:
            result = await transport.send_alert(payload_from_record(record))
        except Exception as exc:
            error = sanitize_alert_text(exc)
            result = None
        else:
            error = result.error or "Alert transport returned FAILED"

        if result is not None and result.success:
            await service.mark_sent(record.alert_id)
            summary.sent += 1
            continue

        next_attempt_at = datetime.now(KST) + timedelta(
            seconds=min(300, 2 ** max(record.attempts, 0))
        )
        await service.mark_failed(
            record.alert_id,
            error,
            next_attempt_at=next_attempt_at,
        )
        summary.failed += 1

    return summary
