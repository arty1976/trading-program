import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import delete

from backend.alerts.alert_models import (
    AlertDeliveryResult,
    AlertPayload,
    AlertSeverity,
    AlertStatus,
)
from backend.alerts.alert_outbox import AlertOutboxService
from backend.db.models.system import AlertOutbox
from backend.db.session import get_session
from backend.manage_alerts import async_main, build_parser


@pytest_asyncio.fixture(autouse=True)
async def clear_alert_outbox():
    async with get_session() as session:
        await session.execute(delete(AlertOutbox))
    yield


async def invoke(argv: list[str]) -> int:
    return await async_main(build_parser().parse_args(argv))


@pytest.mark.asyncio
async def test_send_test_without_confirmation_is_network_free(capsys):
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        exit_code = await invoke(["--send-test", "--json"])
    assert exit_code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["dry_run"] is True
    assert result["network_calls"] == 0
    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_real_telegram_requires_complete_config(capsys):
    settings = SimpleNamespace(
        TELEGRAM_ALERTS_ENABLED=True,
        TELEGRAM_BOT_TOKEN=None,
        TELEGRAM_CHAT_ID=None,
    )
    with patch("backend.config.get_settings", return_value=settings), patch(
        "httpx.AsyncClient.post", new_callable=AsyncMock
    ) as post:
        exit_code = await invoke(
            ["--send-test", "--confirm-real-telegram", "--json"]
        )
    assert exit_code == 2
    assert "incomplete" in capsys.readouterr().out
    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_once_without_confirmation_is_rejected(capsys):
    exit_code = await invoke(["--process-once", "--json"])
    assert exit_code == 2
    assert "confirm-real-telegram" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_list_pending_and_failed_outputs_safe_json(capsys):
    service = AlertOutboxService()
    pending = await service.enqueue_alert(
        AlertPayload(
            event_type="CLI_PENDING",
            severity=AlertSeverity.WARNING,
            title="Pending",
            message="Pending alert",
            dedupe_key="cli-pending",
        )
    )
    failed = await service.enqueue_alert(
        AlertPayload(
            event_type="CLI_FAILED",
            severity=AlertSeverity.CRITICAL,
            title="Failed",
            message="Failed alert",
            dedupe_key="cli-failed",
        )
    )
    await service.mark_failed(failed.alert_id, "token=private-value")

    assert await invoke(["--list-pending", "--json"]) == 0
    pending_rows = json.loads(capsys.readouterr().out)
    assert [row["alert_id"] for row in pending_rows] == [pending.alert_id]

    assert await invoke(["--list-failed", "--json"]) == 0
    failed_output = capsys.readouterr().out
    assert "private-value" not in failed_output
    assert failed.alert_id in failed_output


@pytest.mark.asyncio
async def test_process_once_transport_failure_records_db_and_returns_exit_3(capsys):
    service = AlertOutboxService()
    record = await service.enqueue_alert(
        AlertPayload(
            event_type="CLI_PROCESS_FAILURE",
            severity=AlertSeverity.CRITICAL,
            title="Process failure",
            message="Transport should fail safely",
        )
    )
    settings = SimpleNamespace(
        TELEGRAM_ALERTS_ENABLED=True,
        TELEGRAM_BOT_TOKEN="fake-token",
        TELEGRAM_CHAT_ID="fake-chat",
        TELEGRAM_ALERT_MAX_RETRIES=3,
        TELEGRAM_ALERT_DEDUPE_WINDOW_SECONDS=60,
    )
    failed = AlertDeliveryResult(
        success=False,
        status=AlertStatus.FAILED,
        error="transport failed",
    )
    with patch("backend.config.get_settings", return_value=settings), patch(
        "backend.manage_alerts.TelegramTransport.send_alert",
        new=AsyncMock(return_value=failed),
    ):
        exit_code = await invoke(
            ["--process-once", "--confirm-real-telegram", "--json"]
        )
    assert exit_code == 3
    assert json.loads(capsys.readouterr().out)["failed"] == 1
    async with get_session() as session:
        stored = await session.get(AlertOutbox, record.id)
    assert stored.status == AlertStatus.FAILED.value
