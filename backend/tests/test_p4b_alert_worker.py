from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from backend.alerts.alert_models import AlertPayload, AlertSeverity, AlertStatus
from backend.alerts.alert_outbox import (
    AlertDeliveryBlockedError,
    AlertOutboxService,
)
from backend.alerts.alert_worker import process_pending_alerts
from backend.alerts.telegram_transport import FakeTelegramTransport
from backend.db.models.system import AlertOutbox
from backend.db.session import get_session


@pytest_asyncio.fixture(autouse=True)
async def clear_alert_outbox():
    async with get_session() as session:
        await session.execute(delete(AlertOutbox))
    yield


def service(max_attempts: int = 3) -> AlertOutboxService:
    return AlertOutboxService(
        settings=SimpleNamespace(
            TELEGRAM_ALERT_MAX_RETRIES=max_attempts,
            TELEGRAM_ALERT_DEDUPE_WINDOW_SECONDS=0,
        )
    )


def payload():
    return AlertPayload(
        event_type="WORKER_TEST",
        severity=AlertSeverity.CRITICAL,
        title="Worker test",
        message="Worker delivery test",
        trading_mode="live_auto",
    )


@pytest.mark.asyncio
async def test_process_pending_marks_sent_on_fake_success():
    outbox = service()
    record = await outbox.enqueue_alert(payload())
    summary = await process_pending_alerts(
        FakeTelegramTransport(),
        outbox_service=outbox,
    )
    assert summary.sent == 1
    async with get_session() as session:
        stored = await session.get(AlertOutbox, record.id)
    assert stored.status == AlertStatus.SENT.value
    assert stored.attempts == 1


@pytest.mark.asyncio
async def test_process_pending_marks_final_failure_and_blocks_live():
    outbox = service(max_attempts=1)
    record = await outbox.enqueue_alert(payload())
    summary = await process_pending_alerts(
        FakeTelegramTransport(should_fail=True),
        outbox_service=outbox,
    )
    assert summary.failed == 1
    async with get_session() as session:
        stored = await session.get(AlertOutbox, record.id)
    assert stored.status == AlertStatus.FAILED.value
    assert stored.attempts == 1
    assert stored.next_attempt_at is None
    with pytest.raises(AlertDeliveryBlockedError):
        await outbox.assert_live_delivery_ready("live_auto")
    await outbox.assert_live_delivery_ready("dry_run")


@pytest.mark.asyncio
async def test_failed_error_is_masked_before_storage():
    outbox = service(max_attempts=1)
    record = await outbox.enqueue_alert(payload())
    await outbox.mark_failed(record.alert_id, "password=private-value")
    async with get_session() as session:
        stored = (
            await session.execute(
                select(AlertOutbox).where(AlertOutbox.alert_id == record.alert_id)
            )
        ).scalar_one()
    assert "private-value" not in stored.last_error
    assert "********" in stored.last_error
