from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from backend.alerts.alert_models import AlertPayload, AlertSeverity, AlertStatus
from backend.alerts.alert_outbox import AlertOutboxService, AlertPersistenceError
from backend.alerts.facade import enqueue_operational_alert
from backend.db.models.system import AlertOutbox
from backend.db.session import get_session


@pytest_asyncio.fixture(autouse=True)
async def clear_alert_outbox():
    async with get_session() as session:
        await session.execute(delete(AlertOutbox))
    yield


def payload(**overrides):
    values = {
        "event_type": "SAFETY_LATCH_TRIPPED",
        "severity": AlertSeverity.CRITICAL,
        "title": "Safety latch tripped",
        "message": "Runtime safety latch stopped trading",
        "trading_mode": "live_auto",
        "dedupe_key": "safety:kill_switch",
        "details": {"state": "TRIPPED"},
    }
    values.update(overrides)
    return AlertPayload(**values)


@pytest.mark.asyncio
async def test_enqueue_critical_alert_persists_safe_payload():
    record = await AlertOutboxService().enqueue_alert(payload())
    assert record.status == AlertStatus.PENDING.value
    assert record.severity == AlertSeverity.CRITICAL.value
    assert record.channel == "TELEGRAM"

    async with get_session() as session:
        stored = (
            await session.execute(
                select(AlertOutbox).where(AlertOutbox.alert_id == record.alert_id)
            )
        ).scalar_one()
    assert stored.details == {"state": "TRIPPED"}


@pytest.mark.asyncio
async def test_enqueue_masks_secret_like_fields_and_raw_responses():
    secret = "super-private-value"
    record = await AlertOutboxService().enqueue_alert(
        payload(
            message=f"token={secret} Bearer abc.def.ghi",
            details={
                "account_number": "12345678-01",
                "raw_broker_response": {"password": secret},
                "safe_count": 2,
            },
        )
    )
    serialized = repr(
        {"message": record.message, "details": record.details}
    )
    assert secret not in serialized
    assert "12345678-01" not in serialized
    assert "abc.def.ghi" not in serialized
    assert record.details["safe_count"] == 2


@pytest.mark.asyncio
async def test_duplicate_dedupe_creates_suppressed_record():
    first = await AlertOutboxService().enqueue_alert(payload())
    second = await AlertOutboxService().enqueue_alert(payload())
    assert first.status == AlertStatus.PENDING.value
    assert second.status == AlertStatus.SUPPRESSED.value


@pytest.mark.asyncio
async def test_list_pending_returns_only_pending():
    service = AlertOutboxService()
    pending = await service.enqueue_alert(payload(dedupe_key="pending"))
    await service.mark_failed(pending.alert_id, "temporary failure")
    expected = await service.enqueue_alert(payload(dedupe_key="still-pending"))
    records = await service.list_pending_alerts()
    assert [record.alert_id for record in records] == [expected.alert_id]


@pytest.mark.asyncio
async def test_critical_live_persistence_failure_is_fail_closed():
    @asynccontextmanager
    async def unavailable_session():
        raise RuntimeError("database unavailable")
        yield

    service = AlertOutboxService(
        unavailable_session,
        settings=SimpleNamespace(
            TELEGRAM_ALERT_MAX_RETRIES=3,
            TELEGRAM_ALERT_DEDUPE_WINDOW_SECONDS=60,
        ),
    )
    with pytest.raises(AlertPersistenceError):
        await enqueue_operational_alert(
            event_type="RECONCILIATION_MISMATCH",
            severity="CRITICAL",
            title="Reconciliation mismatch",
            message="Mismatch blocks live trading",
            trading_mode="live_auto",
            outbox_service=service,
        )
