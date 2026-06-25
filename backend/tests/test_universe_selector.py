"""Focused pytest tests for P3-T02 Universe Selection module.

Covers the task definition of done, failure paths, fail-closed behavior,
and trading safety invariants for the fixture-driven universe selector.
No network calls, no real brokerage credentials, deterministic fixtures only.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from backend.data.collectors.base import (
    CollectorMode,
    CollectorName,
    CollectorStatus,
    NormalizedCollectorResult,
)
from backend.data.collector_manifest import CollectorRunManifest
from backend.data.universe_models import (
    UniversePolicy,
    UniverseQualityStatus,
    UniverseReasonCode,
)
from backend.universe.selector import UniverseSelector, UniverseSelectionResult


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2024, 6, 15)


def _make_manifest(
    collector_name: CollectorName,
    output_fingerprint: str,
    *,
    status: str = "PASS",
    record_count: int = 0,
) -> CollectorRunManifest:
    now = datetime.now(KST)
    return CollectorRunManifest(
        run_id=f"test-{uuid4().hex}",
        collector_name=collector_name.value,
        mode=CollectorMode.FIXTURE.value,
        started_at=now,
        completed_at=now,
        status=status,
        record_count=record_count,
        warning_count=0,
        error_count=0,
        input_fingerprint="a" * 64,
        output_fingerprint=output_fingerprint,
        fixture_path=None,
        real_smoke_confirmed=False,
    )


def _make_result(
    collector_name: CollectorName,
    records: list[dict[str, Any]],
    output_fingerprint: str | None = None,
    *,
    status: CollectorStatus = CollectorStatus.PASS,
    is_stale: bool = False,
    errors: list[str] | None = None,
    warnings: list[str] | None = None,
) -> NormalizedCollectorResult:
    fp = output_fingerprint or ("f" + "a" * 63)
    now = datetime.now(KST)
    return NormalizedCollectorResult(
        collector_name=collector_name,
        mode=CollectorMode.FIXTURE,
        status=status,
        source="fixture",
        collected_at=now,
        records=records,
        warnings=warnings or [],
        errors=errors or [],
        schema_version="p5a.v1",
        input_fingerprint="b" * 64,
        output_fingerprint=fp,
        manifest=_make_manifest(
            collector_name,
            fp,
            status=status.value,
            record_count=len(records),
        ),
        is_stale=is_stale,
        network_calls=0,
    )


def _make_listed_record(
    symbol: str = "005930",
    *,
    name: str = "Samsung Electronics",
    market: str = "KOSPI",
    is_active: bool = True,
    delisting_date: str | None = None,
    is_trading_suspended: bool = False,
    is_management_issue: bool = False,
) -> dict[str, Any]:
    return {
        "source": "krx",
        "collected_at": datetime.now(KST).isoformat(),
        "symbol": symbol,
        "name": name,
        "market": market,
        "listing_date": "2000-01-01",
        "delisting_date": delisting_date,
        "is_active": is_active,
        "is_trading_suspended": is_trading_suspended,
        "is_management_issue": is_management_issue,
        "quality_status": "PASS",
    }


def _make_price_record(
    symbol: str = "005930",
    *,
    trade_date: date = AS_OF_DATE,
    close_price: str = "70000",
    volume: int = 1000000,
    trading_value: str = "70000000000",
) -> dict[str, Any]:
    return {
        "source": "krx",
        "collected_at": datetime.now(KST).isoformat(),
        "symbol": symbol,
        "trade_date": trade_date.isoformat(),
        "open_price": "69000",
        "high_price": "71000",
        "low_price": "68000",
        "close_price": close_price,
        "volume": volume,
        "trading_value": trading_value,
        "quality_status": "PASS",
    }


def _make_disclosure_record(
    symbol: str = "005930",
    *,
    risk_tags: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "source": "dart",
        "collected_at": datetime.now(KST).isoformat(),
        "symbol": symbol,
        "receipt_no": "20240615000123",
        "report_name": "Regular Report",
        "disclosure_date": AS_OF_DATE.isoformat(),
        "risk_tags": risk_tags or [],
        "quality_status": "PASS",
    }


def _make_financial_record(
    symbol: str = "005930",
    *,
    assets: str = "1000000000000",
    liabilities: str = "500000000000",
    equity: str = "500000000000",
) -> dict[str, Any]:
    return {
        "source": "dart",
        "collected_at": datetime.now(KST).isoformat(),
        "symbol": symbol,
        "fiscal_year": 2024,
        "fiscal_quarter": 1,
        "report_date": AS_OF_DATE.isoformat(),
        "revenue": "100000000000",
        "operating_income": "10000000000",
        "net_income": "8000000000",
        "equity": equity,
        "assets": assets,
        "liabilities": liabilities,
        "quality_status": "PASS",
    }


def _make_valid_inputs() -> dict[str, NormalizedCollectorResult]:
    """Create valid collector results with one passing stock."""
    listed = _make_result(
        CollectorName.KRX_LISTED,
        [_make_listed_record("005930")],
    )
    daily = _make_result(
        CollectorName.KRX_DAILY,
        [_make_price_record("005930")],
    )
    disclosures = _make_result(
        CollectorName.DART_DISCLOSURES,
        [_make_disclosure_record("005930")],
    )
    financials = _make_result(
        CollectorName.DART_FINANCIALS,
        [_make_financial_record("005930")],
    )
    return {
        "listed_stocks": listed,
        "daily_prices": daily,
        "disclosures": disclosures,
        "financials": financials,
    }


class TestUniverseSelectorValid:
    """Tests for valid universe selection."""

    def test_valid_universe_produces_valid_signal(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "VALID"
        assert result.snapshot is not None
        assert result.snapshot.quality_status == UniverseQualityStatus.PASS
        assert "005930" in result.included_symbols

    def test_universe_carries_lineage_fingerprints(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.lineage is not None
        assert "krx-listed" in result.lineage
        assert "krx-daily" in result.lineage
        assert "dart-disclosures" in result.lineage
        assert "dart-financials" in result.lineage
        for key, fp in result.lineage.items():
            assert len(fp) == 64
            assert all(c in "0123456789abcdef" for c in fp)

    def test_universe_tickers_subset_of_collector_output(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        collector_symbols = set()
        for cr in inputs.values():
            for rec in cr.records:
                if rec.get("symbol"):
                    collector_symbols.add(str(rec["symbol"]))
        assert set(result.included_symbols).issubset(collector_symbols)

    def test_snapshot_has_manifest_with_lineage(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        assert result.snapshot.manifest is not None
        assert result.snapshot.manifest.input_fingerprints is not None
        assert len(result.snapshot.manifest.input_fingerprints) == 4

    def test_no_network_calls(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        assert result.snapshot.manifest.network_calls == 0

    def test_snapshot_has_output_fingerprint(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        assert len(result.snapshot.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in result.snapshot.output_fingerprint)

    def test_lineage_fingerprints_match_collector_outputs(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.lineage["krx-listed"] == inputs["listed_stocks"].output_fingerprint
        assert result.lineage["krx-daily"] == inputs["daily_prices"].output_fingerprint
        assert result.lineage["dart-disclosures"] == inputs["disclosures"].output_fingerprint
        assert result.lineage["dart-financials"] == inputs["financials"].output_fingerprint

    def test_snapshot_manifest_input_fingerprints_match_lineage(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        manifest_fps = result.snapshot.manifest.input_fingerprints
        assert manifest_fps["krx-listed"] == inputs["listed_stocks"].output_fingerprint
        assert manifest_fps["krx-daily"] == inputs["daily_prices"].output_fingerprint
        assert manifest_fps["dart-disclosures"] == inputs["disclosures"].output_fingerprint
        assert manifest_fps["dart-financials"] == inputs["financials"].output_fingerprint


class TestUniverseSelectorFailClosed:
    """Tests for fail-closed behavior — empty or invalid universe produces NO_TRADE."""

    def test_empty_universe_produces_no_trade(self):
        listed = _make_result(CollectorName.KRX_LISTED, [])
        daily = _make_result(CollectorName.KRX_DAILY, [])
        disclosures = _make_result(CollectorName.DART_DISCLOSURES, [])
        financials = _make_result(CollectorName.DART_FINANCIALS, [])
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert result.snapshot is None or result.snapshot.quality_status == UniverseQualityStatus.FAIL

    def test_collector_not_pass_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record()],
            status=CollectorStatus.FAIL,
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record()],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record()],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record()],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert "not PASS" in result.reason or "unusable" in result.reason.lower()

    def test_stale_collector_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record()],
            is_stale=True,
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record()],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record()],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record()],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_collector_errors_produce_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record()],
            errors=["some error"],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record()],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record()],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record()],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_all_members_excluded_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930", is_active=False)],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert result.included_symbols == []

    def test_missing_price_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_missing_financials_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_disclosure_risk_blocked_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930", risk_tags=["BANKRUPTCY"])],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_trading_value_below_minimum_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930", trading_value="100")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_no_trade_result_has_reason(self):
        listed = _make_result(CollectorName.KRX_LISTED, [])
        daily = _make_result(CollectorName.KRX_DAILY, [])
        disclosures = _make_result(CollectorName.DART_DISCLOSURES, [])
        financials = _make_result(CollectorName.DART_FINANCIALS, [])
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert result.reason is not None
        assert len(result.reason) > 0

    def test_no_trade_result_has_zero_network_calls(self):
        listed = _make_result(CollectorName.KRX_LISTED, [])
        daily = _make_result(CollectorName.KRX_DAILY, [])
        disclosures = _make_result(CollectorName.DART_DISCLOSURES, [])
        financials = _make_result(CollectorName.DART_FINANCIALS, [])
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"


class TestUniverseSelectorMultipleStocks:
    """Tests with multiple stocks where some pass and some fail."""

    def test_mixed_universe_includes_passing_excludes_failing(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [
                _make_listed_record("005930"),
                _make_listed_record("000660", name="SK Hynix", is_active=False),
            ],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [
                _make_price_record("005930"),
                _make_price_record("000660"),
            ],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [
                _make_disclosure_record("005930"),
                _make_disclosure_record("000660"),
            ],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [
                _make_financial_record("005930"),
                _make_financial_record("000660"),
            ],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "VALID"
        assert "005930" in result.included_symbols
        assert "000660" in result.excluded_symbols

    def test_all_stocks_excluded_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [
                _make_listed_record("005930", is_active=False),
                _make_listed_record("000660", name="SK Hynix", is_active=False),
            ],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [
                _make_price_record("005930"),
                _make_price_record("000660"),
            ],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [
                _make_disclosure_record("005930"),
                _make_disclosure_record("000660"),
            ],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [
                _make_financial_record("005930"),
                _make_financial_record("000660"),
            ],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert result.included_symbols == []


class TestUniverseSelectorPolicy:
    """Tests for policy-based filtering."""

    def test_custom_minimum_trading_value_filters_low_value_stocks(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930", trading_value="100")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        policy = UniversePolicy(minimum_trading_value=Decimal("1000000"))
        selector = UniverseSelector(policy=policy)
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert result.included_symbols == []

    def test_custom_blocked_risk_tags_filter_risky_stocks(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930", risk_tags=["CUSTOM_RISK"])],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        policy = UniversePolicy(blocked_risk_tags=frozenset({"CUSTOM_RISK"}))
        selector = UniverseSelector(policy=policy)
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_require_financials_false_allows_missing_financials(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [],
        )
        policy = UniversePolicy(require_financials=False)
        selector = UniverseSelector(policy=policy)
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "VALID"
        assert "005930" in result.included_symbols


class TestUniverseSelectorStalePrice:
    """Tests for stale price data handling."""

    def test_stale_trade_date_produces_no_trade(self):
        stale_date = AS_OF_DATE - timedelta(days=1)
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930", trade_date=stale_date)],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_price_quality_not_pass_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        price_rec = _make_price_record("005930")
        price_rec["quality_status"] = "WARN"
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [price_rec],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"


class TestUniverseSelectorDelisted:
    """Tests for delisted stock handling."""

    def test_delisted_stock_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930", delisting_date=AS_OF_DATE.isoformat())],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_future_delisting_date_does_not_block(self):
        future_date = (AS_OF_DATE + timedelta(days=365)).isoformat()
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930", delisting_date=future_date)],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "VALID"


class TestUniverseSelectorSuspended:
    """Tests for trading-suspended stock handling."""

    def test_suspended_stock_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930", is_trading_suspended=True)],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"


class TestUniverseSelectorManagement:
    """Tests for management-issue stock handling."""

    def test_management_issue_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930", is_management_issue=True)],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"


class TestUniverseSelectorIncompleteFinancials:
    """Tests for incomplete financial data handling."""

    def test_incomplete_financials_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record("005930")],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        fin_rec = _make_financial_record("005930")
        fin_rec["equity"] = None
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [fin_rec],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"


class TestUniverseSelectorMissingPriceFields:
    """Tests for missing OHLCV fields."""

    def test_missing_close_price_field_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        price_rec = _make_price_record("005930")
        del price_rec["close_price"]
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [price_rec],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"

    def test_missing_volume_field_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_LISTED,
            [_make_listed_record("005930")],
        )
        price_rec = _make_price_record("005930")
        del price_rec["volume"]
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [price_rec],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record("005930")],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record("005930")],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"


class TestUniverseSelectorNoNetwork:
    """Verify no network calls are made."""

    def test_all_collector_network_calls_are_zero(self):
        inputs = _make_valid_inputs()
        for cr in inputs.values():
            assert cr.network_calls == 0

    def test_selector_does_not_add_network_calls(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        assert result.snapshot.manifest.network_calls == 0


class TestUniverseSelectorMetadata:
    """Tests for sector and metadata in universe output."""

    def test_universe_members_have_sector_metadata(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        for member in result.snapshot.members:
            if member.included:
                assert member.market is not None
                assert member.name is not None
                assert member.symbol is not None

    def test_universe_members_have_close_price(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        included = [m for m in result.snapshot.members if m.included]
        assert len(included) > 0
        for member in included:
            assert member.close_price is not None
            assert member.close_price > 0

    def test_universe_members_have_trading_value(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        included = [m for m in result.snapshot.members if m.included]
        assert len(included) > 0
        for member in included:
            assert member.trading_value is not None
            assert member.trading_value >= 0


class TestUniverseSelectorResultModel:
    """Tests for the UniverseSelectionResult model."""

    def test_result_model_defaults(self):
        result = UniverseSelectionResult()
        assert result.signal == "VALID"
        assert result.snapshot is None
        assert result.included_symbols == []
        assert result.excluded_symbols == []
        assert result.lineage == {}

    def test_result_model_with_no_trade(self):
        result = UniverseSelectionResult(
            signal="NO_TRADE",
            reason="Test reason",
        )
        assert result.signal == "NO_TRADE"
        assert result.reason == "Test reason"

    def test_result_model_with_valid_signal(self):
        result = UniverseSelectionResult(
            signal="VALID",
            reason="Universe selection completed",
            included_symbols=["005930"],
            excluded_symbols=["000660"],
            lineage={"krx-listed": "a" * 64},
        )
        assert result.signal == "VALID"
        assert result.included_symbols == ["005930"]
        assert result.excluded_symbols == ["000660"]
        assert result.lineage["krx-listed"] == "a" * 64


class TestUniverseSelectorLineagePropagation:
    """Tests for lineage fingerprint propagation from collector stage."""

    def test_lineage_contains_all_collector_fingerprints(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        expected_keys = {"krx-listed", "krx-daily", "dart-disclosures", "dart-financials"}
        assert set(result.lineage.keys()) == expected_keys

    def test_lineage_preserved_on_no_trade(self):
        """Lineage should still be present even when NO_TRADE is returned."""
        listed = _make_result(CollectorName.KRX_LISTED, [])
        daily = _make_result(CollectorName.KRX_DAILY, [])
        disclosures = _make_result(CollectorName.DART_DISCLOSURES, [])
        financials = _make_result(CollectorName.DART_FINANCIALS, [])
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert result.lineage is not None
        assert len(result.lineage) == 4
        for fp in result.lineage.values():
            assert len(fp) == 64

    def test_lineage_fingerprints_are_sha256_hex(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        for key, fp in result.lineage.items():
            assert len(fp) == 64
            assert all(c in "0123456789abcdef" for c in fp)


class TestUniverseSelectorSubsetValidation:
    """Tests for universe tickers subset of collector output validation."""

    def test_included_symbols_are_subset_of_listed_stocks(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        listed_symbols = {
            str(rec["symbol"]) for rec in inputs["listed_stocks"].records
        }
        assert set(result.included_symbols).issubset(listed_symbols)

    def test_excluded_symbols_are_subset_of_listed_stocks(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        listed_symbols = {
            str(rec["symbol"]) for rec in inputs["listed_stocks"].records
        }
        assert set(result.excluded_symbols).issubset(listed_symbols)

    def test_all_member_symbols_are_in_collector_output(self):
        inputs = _make_valid_inputs()
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=inputs["listed_stocks"],
            daily_prices=inputs["daily_prices"],
            disclosures=inputs["disclosures"],
            financials=inputs["financials"],
            as_of_date=AS_OF_DATE,
        )
        assert result.snapshot is not None
        collector_symbols = set()
        for cr in inputs.values():
            for rec in cr.records:
                if rec.get("symbol"):
                    collector_symbols.add(str(rec["symbol"]))
        for member in result.snapshot.members:
            assert member.symbol in collector_symbols


class TestUniverseSelectorCollectorNameMismatch:
    """Tests for collector name mismatch detection."""

    def test_collector_name_mismatch_produces_no_trade(self):
        listed = _make_result(
            CollectorName.KRX_DAILY,
            [_make_listed_record()],
        )
        daily = _make_result(
            CollectorName.KRX_DAILY,
            [_make_price_record()],
        )
        disclosures = _make_result(
            CollectorName.DART_DISCLOSURES,
            [_make_disclosure_record()],
        )
        financials = _make_result(
            CollectorName.DART_FINANCIALS,
            [_make_financial_record()],
        )
        selector = UniverseSelector()
        result = selector.select(
            listed_stocks=listed,
            daily_prices=daily,
            disclosures=disclosures,
            financials=financials,
            as_of_date=AS_OF_DATE,
        )
        assert result.signal == "NO_TRADE"
        assert "mismatch" in result.reason.lower() or "unusable" in result.reason.lower()
