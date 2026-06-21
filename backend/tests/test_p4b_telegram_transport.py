from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.alerts.alert_models import AlertPayload, AlertSeverity, AlertStatus
from backend.alerts.telegram_transport import FakeTelegramTransport, TelegramTransport
from backend.config import Settings


def payload():
    return AlertPayload(
        event_type="TEST_ALERT",
        severity=AlertSeverity.INFO,
        title="Transport test",
        message="No network in unit tests",
    )


def test_alert_and_trading_network_defaults_remain_disabled():
    settings = Settings(_env_file=None)
    assert settings.TELEGRAM_ALERTS_ENABLED is False
    assert settings.LIVE_AUTO_ENABLED is False
    assert settings.KIS_REAL_ORDER_ENABLED is False


@pytest.mark.asyncio
async def test_fake_transport_sends_without_network():
    transport = FakeTelegramTransport()
    result = await transport.send_alert(payload())
    assert result.success is True
    assert result.status is AlertStatus.SENT
    assert transport.sent_payloads == [payload()]


@pytest.mark.asyncio
async def test_real_transport_refuses_without_confirmation():
    client = SimpleNamespace(post=AsyncMock())
    settings = SimpleNamespace(
        TELEGRAM_ALERTS_ENABLED=True,
        TELEGRAM_BOT_TOKEN="fake-bot-token",
        TELEGRAM_CHAT_ID="fake-chat-id",
    )
    result = await TelegramTransport(
        settings=settings,
        confirmed=False,
        client=client,
    ).send_alert(payload())
    assert result.success is False
    client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_real_transport_refuses_missing_credentials_safely():
    client = SimpleNamespace(post=AsyncMock())
    settings = SimpleNamespace(
        TELEGRAM_ALERTS_ENABLED=True,
        TELEGRAM_BOT_TOKEN=None,
        TELEGRAM_CHAT_ID=None,
    )
    result = await TelegramTransport(
        settings=settings,
        confirmed=True,
        client=client,
    ).send_alert(payload())
    assert result.success is False
    assert "credentials" in result.error.lower()
    client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_real_transport_exception_never_exposes_credentials():
    token = "123456789:FAKE_PRIVATE_BOT_TOKEN"
    chat_id = "-1001234567890"
    client = SimpleNamespace(post=AsyncMock(side_effect=RuntimeError(token + chat_id)))
    settings = SimpleNamespace(
        TELEGRAM_ALERTS_ENABLED=True,
        TELEGRAM_BOT_TOKEN=token,
        TELEGRAM_CHAT_ID=chat_id,
    )
    result = await TelegramTransport(
        settings=settings,
        confirmed=True,
        client=client,
    ).send_alert(payload())
    assert result.success is False
    assert token not in result.error
    assert chat_id not in result.error
