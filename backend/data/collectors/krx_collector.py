"""KRX fixture/mock collector contracts; real endpoints remain intentionally unwired."""

from __future__ import annotations

from datetime import date

from backend.config import get_settings
from backend.data.collectors.base import (
    BaseCollector,
    CollectorAuthError,
    CollectorMode,
    CollectorName,
    CollectorNetworkError,
    CollectorSchemaError,
    NormalizedCollectorResult,
)
from backend.data.collectors.fixture_loader import replay_collector_fixture


class _KrxContractCollector(BaseCollector):
    async def collect(
        self,
        *,
        target_date: date | None = None,
        symbol: str | None = None,
    ) -> NormalizedCollectorResult:
        if self.mode in {CollectorMode.FIXTURE, CollectorMode.MOCK}:
            if self.fixture_path is None:
                raise CollectorSchemaError("Fixture/mock mode requires a fixture path")
            return replay_collector_fixture(
                self.collector_name,
                self.fixture_path,
                mode=self.mode,
                target_date=target_date,
                symbol=symbol,
            )

        self.require_real_smoke_confirmation()
        settings = self.settings or get_settings()
        api_key = getattr(settings, "KRX_API_KEY", None)
        if not api_key or str(api_key).startswith("your_"):
            raise CollectorAuthError("KRX real data smoke credential is not configured")
        raise CollectorNetworkError(
            "KRX real smoke transport is intentionally unavailable in P5A"
        )


class KRXListedStockCollector(_KrxContractCollector):
    collector_name = CollectorName.KRX_LISTED


class KRXDailyPriceCollector(_KrxContractCollector):
    collector_name = CollectorName.KRX_DAILY
