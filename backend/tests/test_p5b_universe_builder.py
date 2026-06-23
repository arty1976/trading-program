from datetime import date
from decimal import Decimal
from pathlib import Path

from backend.data.collectors.base import CollectorStatus
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.universe_builder import UniverseBuilder
from backend.data.universe_models import (
    UniversePolicy,
    UniverseQualityStatus,
    UniverseReasonCode,
)


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)


def _inputs(*, daily_target=AS_OF):
    return {
        "listed_stocks": replay_collector_fixture(
            "krx-listed", FIXTURES / "krx_listed_stocks_sample.json"
        ),
        "daily_prices": replay_collector_fixture(
            "krx-daily",
            FIXTURES / "krx_daily_prices_sample.json",
            target_date=daily_target,
        ),
        "disclosures": replay_collector_fixture(
            "dart-disclosures", FIXTURES / "dart_disclosures_sample.json"
        ),
        "financials": replay_collector_fixture(
            "dart-financials", FIXTURES / "dart_financials_sample.json"
        ),
    }


def _member(snapshot, symbol):
    return next(item for item in snapshot.members if item.symbol == symbol)


def test_builder_combines_four_collectors_and_excludes_financial_gap():
    snapshot = UniverseBuilder().build(**_inputs(), as_of_date=AS_OF)
    assert snapshot.quality_status is UniverseQualityStatus.PASS
    assert snapshot.included_symbols == ["005930"]
    assert snapshot.excluded_symbols == ["000660"]
    assert _member(snapshot, "000660").reason_codes == [
        UniverseReasonCode.FINANCIAL_DATA_INCOMPLETE
    ]
    assert snapshot.manifest.input_fingerprints.keys() == {
        "krx-listed",
        "krx-daily",
        "dart-disclosures",
        "dart-financials",
    }
    assert snapshot.manifest.network_calls == 0


def test_suspended_management_and_delisted_records_are_excluded():
    inputs = _inputs()
    listed = inputs["listed_stocks"].model_copy(deep=True)
    listed.records[0]["is_trading_suspended"] = True
    listed.records[1]["is_management_issue"] = True
    listed.records[1]["is_active"] = False
    listed.records[1]["delisting_date"] = "2026-06-01"
    inputs["listed_stocks"] = listed

    snapshot = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
    assert snapshot.quality_status is UniverseQualityStatus.FAIL
    assert UniverseReasonCode.TRADING_SUSPENDED in _member(
        snapshot, "005930"
    ).reason_codes
    sk_codes = _member(snapshot, "000660").reason_codes
    assert UniverseReasonCode.MANAGEMENT_ISSUE in sk_codes
    assert UniverseReasonCode.LISTING_INACTIVE in sk_codes
    assert UniverseReasonCode.DELISTED in sk_codes


def test_missing_required_price_and_low_liquidity_are_fail_closed():
    inputs = _inputs()
    prices = inputs["daily_prices"].model_copy(deep=True)
    prices.records[0].pop("close_price")
    prices.records[1]["trading_value"] = "1"
    inputs["daily_prices"] = prices

    snapshot = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
    assert snapshot.quality_status is UniverseQualityStatus.FAIL
    assert UniverseReasonCode.REQUIRED_PRICE_FIELDS_MISSING in _member(
        snapshot, "005930"
    ).reason_codes
    assert UniverseReasonCode.TRADING_VALUE_BELOW_MINIMUM in _member(
        snapshot, "000660"
    ).reason_codes


def test_missing_daily_record_is_an_explicit_exclusion():
    inputs = _inputs()
    prices = inputs["daily_prices"].model_copy(deep=True)
    prices.records = [row for row in prices.records if row["symbol"] != "000660"]
    inputs["daily_prices"] = prices
    snapshot = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
    assert UniverseReasonCode.DAILY_PRICE_MISSING in _member(
        snapshot, "000660"
    ).reason_codes
    assert snapshot.included_symbols == ["005930"]


def test_blocking_disclosure_risk_tag_excludes_symbol():
    inputs = _inputs()
    disclosures = inputs["disclosures"].model_copy(deep=True)
    disclosures.records[0]["risk_tags"] = ["DELISTING_RISK"]
    inputs["disclosures"] = disclosures
    snapshot = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
    samsung = _member(snapshot, "005930")
    assert UniverseReasonCode.DISCLOSURE_RISK_BLOCKED in samsung.reason_codes
    assert samsung.risk_tags == ["DELISTING_RISK"]


def test_stale_collector_result_blocks_entire_universe():
    inputs = _inputs(daily_target=date(2026, 6, 23))
    snapshot = UniverseBuilder().build(
        **inputs,
        as_of_date=date(2026, 6, 23),
    )
    assert inputs["daily_prices"].status is CollectorStatus.WARN
    assert snapshot.quality_status is UniverseQualityStatus.FAIL
    assert snapshot.included_symbols == []
    assert "COLLECTOR_STALE:krx-daily" in snapshot.errors


def test_policy_minimum_trading_value_is_configurable():
    policy = UniversePolicy(minimum_trading_value=Decimal("900000000000"))
    snapshot = UniverseBuilder(policy).build(**_inputs(), as_of_date=AS_OF)
    assert snapshot.quality_status is UniverseQualityStatus.FAIL
    assert all(
        UniverseReasonCode.TRADING_VALUE_BELOW_MINIMUM in member.reason_codes
        or UniverseReasonCode.FINANCIAL_DATA_INCOMPLETE in member.reason_codes
        for member in snapshot.members
    )


def test_pass_collector_warning_promotes_universe_to_warn():
    inputs = _inputs()
    listed = inputs["listed_stocks"].model_copy(
        update={"warnings": ["SOURCE_WARNING"]}
    )
    inputs["listed_stocks"] = listed
    snapshot = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
    assert snapshot.quality_status is UniverseQualityStatus.WARN
    assert snapshot.warnings == ["krx-listed:SOURCE_WARNING"]
    assert snapshot.included_symbols == ["005930"]
