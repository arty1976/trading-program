from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.data.collectors.base import CollectorAuthError, CollectorMode
from backend.data.collectors.dart_collector import (
    DartDisclosureCollector,
    DartFinancialStatementCollector,
)


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"


@pytest.mark.asyncio
async def test_dart_disclosure_maps_risk_tags_without_network():
    collector = DartDisclosureCollector(
        fixture_path=FIXTURES / "dart_disclosures_sample.json"
    )
    result = await collector.collect()
    assert result.network_calls == collector.network_calls == 0
    assert result.records[0]["risk_tags"] == ["CAPITAL_INCREASE"]


@pytest.mark.asyncio
async def test_dart_financial_fixture_allows_nullable_fields_without_network():
    collector = DartFinancialStatementCollector(
        fixture_path=FIXTURES / "dart_financials_sample.json"
    )
    result = await collector.collect()
    assert result.network_calls == 0
    assert result.records[1]["revenue"] is None
    assert result.records[1]["assets"] is None


@pytest.mark.asyncio
async def test_dart_real_smoke_missing_key_fails_without_disclosing_key():
    collector = DartDisclosureCollector(
        mode=CollectorMode.REAL_SMOKE,
        real_smoke_confirmed=True,
        settings=SimpleNamespace(DART_API_KEY=None),
    )
    with pytest.raises(CollectorAuthError, match="not configured"):
        await collector.collect()
    assert collector.network_calls == 0
