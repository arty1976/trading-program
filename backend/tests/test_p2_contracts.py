import pytest
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal
from pydantic import ValidationError

from backend.data.contracts import (
    EodPriceSnapshot, RealtimeQuote, DisclosureBatch, FinancialSnapshot
)

# KST timezone helper
KST = ZoneInfo("Asia/Seoul")

def test_base_snapshot_kst_check():
    # Valid KST datetime
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    quote = RealtimeQuote(
        source="kis",
        as_of=as_of,
        fetched_at=fetched_at,
        snapshot_id="snap_123",
        symbol="005930",
        bid_price=Decimal("50000"),
        ask_price=Decimal("50100"),
        price=Decimal("50050"),
        volume=1000
    )
    assert quote.symbol == "005930"

    # Invalid UTC datetime (violates KST timezone check)
    utc_as_of = datetime(2025, 1, 1, 0, 0, 0, tzinfo=ZoneInfo("UTC"))
    with pytest.raises(ValidationError) as excinfo:
        RealtimeQuote(
            source="kis",
            as_of=utc_as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            symbol="005930",
            bid_price=Decimal("50000"),
            ask_price=Decimal("50100"),
            price=Decimal("50050"),
            volume=1000
        )
    assert "Timezone must be KST" in str(excinfo.value)


def test_base_snapshot_datetime_order():
    as_of = datetime(2025, 1, 1, 10, 0, 0, tzinfo=KST)
    # fetched_at before as_of (invalid order)
    fetched_at = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)

    with pytest.raises(ValidationError) as excinfo:
        RealtimeQuote(
            source="kis",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            symbol="005930",
            bid_price=Decimal("50000"),
            ask_price=Decimal("50100"),
            price=Decimal("50050"),
            volume=1000
        )
    assert "fetched_at must be greater than or equal to as_of" in str(excinfo.value)


def test_base_snapshot_id_whitespace_rejection():
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    # snapshot_id has trailing whitespace
    with pytest.raises(ValidationError) as excinfo:
        RealtimeQuote(
            source="kis",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123 ",
            symbol="005930",
            bid_price=Decimal("50000"),
            ask_price=Decimal("50100"),
            price=Decimal("50050"),
            volume=1000
        )
    assert "snapshot_id must not contain leading or trailing whitespaces" in str(excinfo.value)


def test_symbol_snapshot_invalid_symbol():
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    # 5-digit symbol (violates 6-digit regex)
    with pytest.raises(ValidationError) as excinfo:
        RealtimeQuote(
            source="kis",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            symbol="05930",
            bid_price=Decimal("50000"),
            ask_price=Decimal("50100"),
            price=Decimal("50050"),
            volume=1000
        )
    assert "symbol must be a 6-digit stock code" in str(excinfo.value)


def test_eod_price_snapshot_source_restriction():
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    # source is 'dart' (not allowed for EodPriceSnapshot)
    with pytest.raises(ValidationError) as excinfo:
        EodPriceSnapshot(
            source="dart",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            symbol="005930",
            trade_date=date(2025, 1, 1),
            open_price=Decimal("50000"),
            high_price=Decimal("51000"),
            low_price=Decimal("49900"),
            close_price=Decimal("50500"),
            volume=1000000
        )
    assert "EodPriceSnapshot source must be 'krx' or 'kis'" in str(excinfo.value)


def test_realtime_quote_source_restriction():
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    # source is 'krx' (not allowed for RealtimeQuote)
    with pytest.raises(ValidationError) as excinfo:
        RealtimeQuote(
            source="krx",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            symbol="005930",
            bid_price=Decimal("50000"),
            ask_price=Decimal("50100"),
            price=Decimal("50050"),
            volume=1000
        )
    assert "RealtimeQuote source must be 'kis'" in str(excinfo.value)


def test_disclosure_batch_source_restriction():
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    # source is 'kis' (not allowed for DisclosureBatch)
    with pytest.raises(ValidationError) as excinfo:
        DisclosureBatch(
            source="kis",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            disclosures=[]
        )
    assert "DisclosureBatch source must be 'dart'" in str(excinfo.value)


def test_financial_snapshot_source_restriction():
    as_of = datetime(2025, 1, 1, 9, 0, 0, tzinfo=KST)
    fetched_at = datetime(2025, 1, 1, 9, 5, 0, tzinfo=KST)

    # source is 'krx' (not allowed for FinancialSnapshot)
    with pytest.raises(ValidationError) as excinfo:
        FinancialSnapshot(
            source="krx",
            as_of=as_of,
            fetched_at=fetched_at,
            snapshot_id="snap_123",
            symbol="005930",
            report_id="rep_1",
            period="FY",
            published_at=datetime(2025, 3, 1, 17, 0, 0, tzinfo=KST),
            version="1.0",
            total_assets=Decimal("100"),
            total_liabilities=Decimal("40"),
            equity=Decimal("60"),
            revenue=Decimal("200"),
            operating_income=Decimal("20"),
            net_income=Decimal("15"),
            operating_cash_flow=Decimal("18"),
            current_assets=Decimal("50"),
            current_liabilities=Decimal("30"),
            outstanding_shares=1000000
        )
    assert "FinancialSnapshot source must be 'dart' or 'kis'" in str(excinfo.value)
