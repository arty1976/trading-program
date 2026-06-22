from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.data.collectors.base import (
    CollectorAuthError,
    CollectorMode,
    CollectorNetworkError,
)
from backend.data.collectors.krx_collector import (
    KRXDailyPriceCollector,
    KRXListedStockCollector,
)


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"


@pytest.mark.asyncio
async def test_krx_fixture_collectors_never_perform_network_calls():
    listed = KRXListedStockCollector(
        fixture_path=FIXTURES / "krx_listed_stocks_sample.json"
    )
    daily = KRXDailyPriceCollector(
        mode=CollectorMode.MOCK,
        fixture_path=FIXTURES / "krx_daily_prices_sample.json",
    )
    listed_result = await listed.collect()
    daily_result = await daily.collect(target_date=date(2026, 6, 22))
    assert listed.network_calls == listed_result.network_calls == 0
    assert daily.network_calls == daily_result.network_calls == 0
    assert len(daily_result.records) == 2


@pytest.mark.asyncio
async def test_krx_real_smoke_requires_confirmation_and_key():
    unconfirmed = KRXListedStockCollector(mode=CollectorMode.REAL_SMOKE)
    with pytest.raises(CollectorAuthError, match="confirm-real-data-smoke"):
        await unconfirmed.collect()

    missing_key = KRXListedStockCollector(
        mode=CollectorMode.REAL_SMOKE,
        real_smoke_confirmed=True,
        settings=SimpleNamespace(KRX_API_KEY=None),
    )
    with pytest.raises(CollectorAuthError, match="not configured"):
        await missing_key.collect()
    assert missing_key.network_calls == 0


@pytest.mark.asyncio
async def test_confirmed_krx_real_smoke_remains_unwired_in_p5a():
    collector = KRXListedStockCollector(
        mode=CollectorMode.REAL_SMOKE,
        real_smoke_confirmed=True,
        settings=SimpleNamespace(KRX_API_KEY="configured-but-never-printed"),
    )
    with pytest.raises(CollectorNetworkError, match="intentionally unavailable"):
        await collector.collect()
    assert collector.network_calls == 0
