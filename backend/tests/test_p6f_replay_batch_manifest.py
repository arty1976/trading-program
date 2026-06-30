from __future__ import annotations

import json
from datetime import date

import pytest

from backend.paper_trading.replay_batch_manifest import (
    PaperReplayBatchManifestError,
    build_replay_batch_manifest_entry,
    write_replay_batch_manifest,
)
from backend.tests.p6f_fixtures import build_batch, no_trade_day, pass_day


def _batch():
    return build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )


def test_manifest_entry_is_secret_and_execution_safe():
    entry = build_replay_batch_manifest_entry(_batch())
    serialized = json.dumps(entry, sort_keys=True).lower()
    for forbidden in (
        "broker_order_id",
        "account_no",
        "hashkey",
        "raw_kis",
        "raw_openrouter",
        "api_key",
    ):
        assert forbidden not in serialized
    assert entry["network_calls"] == 0
    assert entry["oms_submit_attempted"] is False


def test_manifest_writer_is_idempotent_by_batch_id(tmp_path):
    path = tmp_path / "batch.jsonl"
    batch = _batch()
    write_replay_batch_manifest(path, batch)
    write_replay_batch_manifest(path, batch)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_manifest_writer_rejects_corrupt_existing_jsonl(tmp_path):
    path = tmp_path / "batch.jsonl"
    path.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(PaperReplayBatchManifestError, match="CORRUPT"):
        write_replay_batch_manifest(path, _batch())
