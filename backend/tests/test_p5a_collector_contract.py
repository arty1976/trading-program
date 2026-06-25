"""Tests for P5A Collector Contract: fixture-based data collector.

Verifies that the fixture-based collector:
- Loads pre-built fixtures without any network calls (network_calls=0)
- Emits NO_TRADE signal on missing/malformed fixtures (fail-closed)
- Includes lineage metadata (source, timestamp, fixture_hash)
- Matches the contract schema expected by Universe and Factor stages
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.data.collector import (
    CollectorMode,
    CollectorName,
    CollectorStatus,
    NormalizedCollectorResult,
    NoTradeCollectorResult,
    replay_collector_fixture,
    safe_collect_from_fixture,
)


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2024, 6, 15)


def _make_valid_fixture(
    collector_name: CollectorName,
    *,
    source: str = "krx",
    records: list[dict] | None = None,
) -> dict:
    """Create a valid fixture payload for the given collector type."""
    if records is None:
        if collector_name == CollectorName.KRX_LISTED:
            records = [
                {
                    "symbol": "005930",
                    "name": "Samsung Electronics",
                    "market": "KOSPI",
                    "listing_date": "2000-01-01",
                    "is_active": True,
                }
            ]
        elif collector_name == CollectorName.KRX_DAILY:
            records = [
                {
                    "symbol": "005930",
                    "trade_date": "2024-06-15",
                    "open_price": "69000",
                    "high_price": "71000",
                    "low_price": "68000",
                    "close_price": "70000",
                    "volume": 1000000,
                    "trading_value": "70000000000",
                }
            ]
        elif collector_name == CollectorName.DART_DISCLOSURES:
            records = [
                {
                    "symbol": "005930",
                    "receipt_no": "20240615000123",
                    "report_name": "Regular Report",
                    "disclosure_date": "2024-06-15",
                    "risk_tags": [],
                }
            ]
        elif collector_name == CollectorName.DART_FINANCIALS:
            records = [
                {
                    "symbol": "005930",
                    "fiscal_year": 2024,
                    "fiscal_quarter": 1,
                    "revenue": "100000000000",
                    "operating_income": "10000000000",
                    "net_income": "8000000000",
                    "equity": "500000000000",
                    "assets": "1000000000000",
                    "liabilities": "500000000000",
                }
            ]
        else:
            records = []

    return {
        "schema_version": "p5a.v1",
        "collector_name": collector_name.value,
        "source": source,
        "collected_at": datetime.now(KST).isoformat(),
        "records": records,
    }


def _write_fixture(fixture: dict, path: Path) -> Path:
    """Write a fixture dict to a JSON file."""
    path.write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


class TestFixtureBasedCollector:
    """Tests for fixture-based data collector without network calls."""

    def test_valid_fixture_produces_valid_result(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.status == CollectorStatus.PASS
        assert result.network_calls == 0
        assert len(result.records) == 1
        assert result.records[0]["symbol"] == "005930"

    def test_network_calls_always_zero(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_LISTED)
        path = _write_fixture(fixture, tmp_path / "krx_listed.json")

        result = replay_collector_fixture(CollectorName.KRX_LISTED, path)

        assert result.network_calls == 0
        assert result.manifest.network_calls == 0

    def test_lineage_metadata_included(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.source is not None
        assert result.source == "krx"
        assert result.collected_at is not None
        assert result.collected_at.tzinfo is not None
        assert result.input_fingerprint is not None
        assert len(result.input_fingerprint) == 64
        assert result.output_fingerprint is not None
        assert len(result.output_fingerprint) == 64
        assert result.manifest.fixture_path is not None

    def test_collector_interface_matches_contract(self, tmp_path: Path) -> None:
        """Verify collector output matches schema expected by downstream stages."""
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.collector_name == CollectorName.KRX_DAILY
        assert result.status == CollectorStatus.PASS
        assert result.schema_version == "p5a.v1"
        assert isinstance(result.records, list)
        assert result.is_stale is False
        assert result.errors == []
        assert result.manifest is not None
        assert result.manifest.status == "PASS"

    def test_collected_at_is_timezone_aware(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.collected_at.tzinfo is not None
        assert result.collected_at.utcoffset() is not None

    def test_manifest_timestamps_are_timezone_aware(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.manifest.started_at.tzinfo is not None
        assert result.manifest.completed_at.tzinfo is not None


class TestFailClosedPolicy:
    """Tests for fail-closed NO_TRADE policy."""

    def test_missing_fixture_emits_no_trade(self, tmp_path: Path) -> None:
        non_existent = tmp_path / "nonexistent.json"

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            non_existent,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "NO_TRADE"
        assert result.result is None
        assert result.network_calls == 0
        assert result.reason is not None

    def test_malformed_fixture_emits_no_trade(self, tmp_path: Path) -> None:
        malformed = tmp_path / "malformed.json"
        malformed.write_text("{invalid json", encoding="utf-8")

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            malformed,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "NO_TRADE"
        assert result.result is None
        assert result.network_calls == 0

    def test_wrong_schema_version_emits_no_trade(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        fixture["schema_version"] = "invalid.version"
        path = _write_fixture(fixture, tmp_path / "wrong_schema.json")

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "NO_TRADE"
        assert result.result is None

    def test_wrong_collector_name_emits_no_trade(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_LISTED)
        fixture["collector_name"] = "krx-daily"
        path = _write_fixture(fixture, tmp_path / "wrong_name.json")

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "NO_TRADE"
        assert result.result is None

    def test_no_random_substitution_on_failure(self, tmp_path: Path) -> None:
        """Verify no random/default values are substituted on failure."""
        non_existent = tmp_path / "nonexistent.json"

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            non_existent,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "NO_TRADE"
        assert result.result is None

    def test_valid_fixture_emits_valid_signal(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "valid.json")

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "VALID"
        assert result.result is not None
        assert result.result.status == CollectorStatus.PASS
        assert result.network_calls == 0

    def test_no_trade_result_has_zero_network_calls(self, tmp_path: Path) -> None:
        non_existent = tmp_path / "nonexistent.json"

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            non_existent,
            target_date=AS_OF_DATE,
        )

        assert result.signal == "NO_TRADE"
        assert result.network_calls == 0


class TestAllCollectorTypes:
    """Tests for all four collector types."""

    def test_krx_listed_collector(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_LISTED)
        path = _write_fixture(fixture, tmp_path / "krx_listed.json")

        result = replay_collector_fixture(CollectorName.KRX_LISTED, path)

        assert result.collector_name == CollectorName.KRX_LISTED
        assert result.status == CollectorStatus.PASS
        assert len(result.records) == 1
        assert result.records[0]["symbol"] == "005930"

    def test_krx_daily_collector(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.collector_name == CollectorName.KRX_DAILY
        assert result.status == CollectorStatus.PASS
        assert len(result.records) == 1

    def test_dart_disclosures_collector(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.DART_DISCLOSURES, source="dart")
        path = _write_fixture(fixture, tmp_path / "dart_disc.json")

        result = replay_collector_fixture(CollectorName.DART_DISCLOSURES, path)

        assert result.collector_name == CollectorName.DART_DISCLOSURES
        assert result.status == CollectorStatus.PASS
        assert len(result.records) == 1

    def test_dart_financials_collector(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.DART_FINANCIALS, source="dart")
        path = _write_fixture(fixture, tmp_path / "dart_fin.json")

        result = replay_collector_fixture(CollectorName.DART_FINANCIALS, path)

        assert result.collector_name == CollectorName.DART_FINANCIALS
        assert result.status == CollectorStatus.PASS
        assert len(result.records) == 1


class TestLineageMetadata:
    """Tests for lineage metadata in collector output."""

    def test_input_fingerprint_is_sha256(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert len(result.input_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in result.input_fingerprint)

    def test_output_fingerprint_is_sha256(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert len(result.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in result.output_fingerprint)

    def test_manifest_contains_fixture_path(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.manifest.fixture_path is not None
        assert path.name in result.manifest.fixture_path

    def test_manifest_contains_source(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY, source="krx")
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.source == "krx"

    def test_manifest_contains_collector_name(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.manifest.collector_name == CollectorName.KRX_DAILY.value


class TestNoNetworkCalls:
    """Verify network_calls=0 is always recorded."""

    def test_result_network_calls_zero(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.network_calls == 0

    def test_manifest_network_calls_zero(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.manifest.network_calls == 0

    def test_safe_collect_network_calls_zero_on_success(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "krx_daily.json")

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.network_calls == 0

    def test_safe_collect_network_calls_zero_on_failure(self, tmp_path: Path) -> None:
        non_existent = tmp_path / "nonexistent.json"

        result = safe_collect_from_fixture(
            CollectorName.KRX_DAILY,
            non_existent,
            target_date=AS_OF_DATE,
        )

        assert result.network_calls == 0


class TestNoTradeCollectorResultModel:
    """Tests for the NoTradeCollectorResult model."""

    def test_valid_result_model(self) -> None:
        result = NoTradeCollectorResult(
            result=None,
            signal="NO_TRADE",
            reason="Test reason",
            collector_name=CollectorName.KRX_DAILY,
            fixture_path="/test/path.json",
            network_calls=0,
        )
        assert result.signal == "NO_TRADE"
        assert result.reason == "Test reason"
        assert result.network_calls == 0

    def test_signal_must_be_valid_or_no_trade(self) -> None:
        with pytest.raises(Exception):
            NoTradeCollectorResult(
                result=None,
                signal="INVALID",
                collector_name=CollectorName.KRX_DAILY,
            )

    def test_network_calls_must_be_non_negative(self) -> None:
        with pytest.raises(Exception):
            NoTradeCollectorResult(
                result=None,
                signal="NO_TRADE",
                collector_name=CollectorName.KRX_DAILY,
                network_calls=-1,
            )


class TestSchemaValidation:
    """Tests for fixture schema validation."""

    def test_empty_records_list_is_valid(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY, records=[])
        path = _write_fixture(fixture, tmp_path / "empty.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.status == CollectorStatus.PASS
        assert len(result.records) == 0
        assert result.network_calls == 0

    def test_fixture_with_source_version(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        fixture["source_version"] = "krx-openapi-2024.06"
        path = _write_fixture(fixture, tmp_path / "with_version.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.manifest.source_version == "krx-openapi-2024.06"

    def test_stale_trade_date_produces_warn(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        fixture["records"][0]["trade_date"] = "2024-06-14"
        path = _write_fixture(fixture, tmp_path / "stale.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
        )

        assert result.status == CollectorStatus.WARN
        assert result.is_stale is True
        assert "STALE_TRADE_DATE" in result.warnings


class TestSymbolFiltering:
    """Tests for symbol-based filtering."""

    def test_symbol_filter_returns_matching_record(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(
            CollectorName.KRX_DAILY,
            records=[
                {
                    "symbol": "005930",
                    "trade_date": "2024-06-15",
                    "open_price": "69000",
                    "high_price": "71000",
                    "low_price": "68000",
                    "close_price": "70000",
                    "volume": 1000000,
                    "trading_value": "70000000000",
                },
                {
                    "symbol": "000660",
                    "trade_date": "2024-06-15",
                    "open_price": "120000",
                    "high_price": "125000",
                    "low_price": "119000",
                    "close_price": "122000",
                    "volume": 500000,
                    "trading_value": "61000000000",
                },
            ],
        )
        path = _write_fixture(fixture, tmp_path / "multi.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
            symbol="005930",
        )

        assert len(result.records) == 1
        assert result.records[0]["symbol"] == "005930"

    def test_symbol_filter_with_no_match_returns_empty(self, tmp_path: Path) -> None:
        fixture = _make_valid_fixture(CollectorName.KRX_DAILY)
        path = _write_fixture(fixture, tmp_path / "single.json")

        result = replay_collector_fixture(
            CollectorName.KRX_DAILY,
            path,
            target_date=AS_OF_DATE,
            symbol="999999",
        )

        assert len(result.records) == 0
        assert result.status == CollectorStatus.PASS
