import json
from datetime import date
from pathlib import Path

import pytest

from backend.data.collector_contracts import (
    CollectorResultUnusableError,
    assert_collector_result_usable_for_factor_engine,
    assert_collector_result_usable_for_universe,
)
from backend.data.collector_manifest import write_collector_manifest
from backend.data.collectors.base import CollectorStatus
from backend.data.collectors.fixture_loader import replay_collector_fixture


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"


def test_manifest_is_append_only_and_contains_no_secret_material(tmp_path):
    secret = "SECRET-VALUE-MUST-NOT-APPEAR"
    result = replay_collector_fixture(
        "krx-listed",
        FIXTURES / "krx_listed_stocks_sample.json",
    )
    path = write_collector_manifest(result.manifest, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload)
    assert payload["record_count"] == 2
    assert secret not in serialized
    assert "api_key" not in serialized.lower()
    with pytest.raises(FileExistsError):
        write_collector_manifest(result.manifest, artifact_root=tmp_path)


def test_failed_result_is_unusable_for_universe():
    result = replay_collector_fixture(
        "krx-listed",
        FIXTURES / "krx_listed_stocks_sample.json",
    ).model_copy(update={"status": CollectorStatus.FAIL, "errors": ["FAILED"]})
    with pytest.raises(CollectorResultUnusableError, match="not PASS"):
        assert_collector_result_usable_for_universe(result)


def test_stale_result_is_unusable_for_factor_engine():
    result = replay_collector_fixture(
        "krx-daily",
        FIXTURES / "krx_daily_prices_sample.json",
        target_date=date(2026, 6, 23),
    )
    with pytest.raises(CollectorResultUnusableError):
        assert_collector_result_usable_for_factor_engine(result)


def test_clean_result_is_usable_and_live_warnings_are_blocked():
    result = replay_collector_fixture(
        "krx-listed",
        FIXTURES / "krx_listed_stocks_sample.json",
    )
    assert_collector_result_usable_for_universe(result)
    assert_collector_result_usable_for_factor_engine(result)

    warned = result.model_copy(update={"warnings": ["NON_FATAL_FIXTURE_WARNING"]})
    assert_collector_result_usable_for_universe(warned, trading_mode="dry_run")
    with pytest.raises(CollectorResultUnusableError, match="blocked in live_auto"):
        assert_collector_result_usable_for_universe(
            warned,
            trading_mode="live_auto",
        )
