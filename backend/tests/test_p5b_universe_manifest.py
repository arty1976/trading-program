import json
from datetime import date
from pathlib import Path

import pytest

from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.universe_builder import UniverseBuilder
from backend.data.universe_manifest import write_universe_manifest


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)


def _build():
    return UniverseBuilder().build(
        listed_stocks=replay_collector_fixture(
            "krx-listed", FIXTURES / "krx_listed_stocks_sample.json"
        ),
        daily_prices=replay_collector_fixture(
            "krx-daily",
            FIXTURES / "krx_daily_prices_sample.json",
            target_date=AS_OF,
        ),
        disclosures=replay_collector_fixture(
            "dart-disclosures", FIXTURES / "dart_disclosures_sample.json"
        ),
        financials=replay_collector_fixture(
            "dart-financials", FIXTURES / "dart_financials_sample.json"
        ),
        as_of_date=AS_OF,
    )


def test_universe_output_fingerprint_is_deterministic():
    first = _build()
    second = _build()
    assert first.snapshot_id == second.snapshot_id
    assert first.output_fingerprint == second.output_fingerprint
    assert first.manifest.reason_counts == {"FINANCIAL_DATA_INCOMPLETE": 1}


def test_universe_manifest_is_append_only_secret_free_evidence(tmp_path):
    snapshot = _build()
    path = write_universe_manifest(snapshot, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["manifest"]["included_count"] == 1
    assert payload["manifest"]["excluded_count"] == 1
    assert payload["manifest"]["network_calls"] == 0
    assert "api_key" not in serialized
    assert "token" not in serialized
    assert "account_no" not in serialized
    with pytest.raises(FileExistsError):
        write_universe_manifest(snapshot, artifact_root=tmp_path)
