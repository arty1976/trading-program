from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.data.schemas.market_data import (
    DailyPriceRecord,
    FinancialStatementRecord,
    ListedStockRecord,
)


KST = ZoneInfo("Asia/Seoul")


def _base_price(**updates):
    payload = {
        "symbol": "005930",
        "trade_date": "2026-06-22",
        "open_price": "70000",
        "high_price": "71500",
        "low_price": "69500",
        "close_price": "71000",
        "volume": 100,
        "source": "fixture",
        "collected_at": datetime(2026, 6, 22, 16, 0, tzinfo=KST),
    }
    payload.update(updates)
    return payload


def test_symbol_is_normalized_and_invalid_symbol_fails():
    record = ListedStockRecord(
        symbol="5930",
        name="Samsung Electronics",
        market="KOSPI",
        listing_date="1975-06-11",
        is_active=True,
        source="fixture",
        collected_at=datetime(2026, 6, 22, tzinfo=KST),
    )
    assert record.symbol == "005930"
    with pytest.raises(ValidationError, match="6-digit"):
        ListedStockRecord(
            symbol="INVALID",
            name="Bad",
            market="KOSPI",
            listing_date="2020-01-01",
            is_active=True,
            source="fixture",
            collected_at=datetime(2026, 6, 22, tzinfo=KST),
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"high_price": "69000"},
        {"low_price": "72000"},
        {"close_price": "0"},
        {"volume": -1},
    ],
)
def test_invalid_ohlcv_relations_fail(updates):
    with pytest.raises(ValidationError):
        DailyPriceRecord.model_validate(_base_price(**updates))


def test_missing_required_price_field_fails():
    payload = _base_price()
    payload.pop("close_price")
    with pytest.raises(ValidationError):
        DailyPriceRecord.model_validate(payload)


def test_collected_at_must_be_timezone_aware():
    with pytest.raises(ValidationError, match="timezone-aware"):
        DailyPriceRecord.model_validate(
            _base_price(collected_at=datetime(2026, 6, 22, 16, 0))
        )


def test_financial_nullable_fields_pass_but_impossible_balance_fails():
    valid = FinancialStatementRecord(
        symbol="000660",
        fiscal_year=2026,
        fiscal_quarter=1,
        source="fixture",
        collected_at=datetime(2026, 6, 22, tzinfo=KST),
    )
    assert valid.revenue is None
    with pytest.raises(ValidationError, match="liabilities cannot exceed assets"):
        FinancialStatementRecord(
            symbol="000660",
            fiscal_year=2026,
            assets="100",
            liabilities="120",
            equity="10",
            source="fixture",
            collected_at=datetime(2026, 6, 22, tzinfo=KST),
        )
