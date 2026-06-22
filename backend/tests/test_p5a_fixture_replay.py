import json
from datetime import date
from pathlib import Path

import pytest

from backend.data.collectors.base import CollectorSchemaError, CollectorStatus
from backend.data.collectors.fixture_loader import (
    load_fixture,
    replay_collector_fixture,
)


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"


def test_valid_listed_stock_fixture_passes_and_fingerprint_is_deterministic():
    path = FIXTURES / "krx_listed_stocks_sample.json"
    first = replay_collector_fixture("krx-listed", path)
    second = replay_collector_fixture("krx-listed", path)
    assert first.status is CollectorStatus.PASS
    assert len(first.records) == 2
    assert first.network_calls == 0
    assert first.input_fingerprint == second.input_fingerprint
    assert first.output_fingerprint == second.output_fingerprint


def test_stale_trade_date_is_flagged_and_record_quality_is_warn():
    result = replay_collector_fixture(
        "krx-daily",
        FIXTURES / "krx_daily_prices_sample.json",
        target_date=date(2026, 6, 23),
    )
    assert result.status is CollectorStatus.WARN
    assert result.is_stale is True
    assert result.warnings == ["STALE_TRADE_DATE"]
    assert all(row["quality_status"] == "WARN" for row in result.records)


def test_fixture_with_sensitive_key_is_rejected(tmp_path):
    path = tmp_path / "unsafe.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "p5a.v1",
                "collector_name": "krx-listed",
                "source": "fixture",
                "collected_at": "2026-06-22T09:00:00+09:00",
                "api_key": "do-not-store",
                "records": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CollectorSchemaError, match="sensitive"):
        load_fixture(path)


def test_fixture_schema_mismatch_fails_closed(tmp_path):
    path = tmp_path / "wrong.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "unknown",
                "collector_name": "krx-listed",
                "source": "fixture",
                "collected_at": "2026-06-22T09:00:00+09:00",
                "records": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CollectorSchemaError, match="Unsupported"):
        replay_collector_fixture("krx-listed", path)
