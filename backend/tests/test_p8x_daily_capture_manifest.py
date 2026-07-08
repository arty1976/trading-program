from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_daily_capture_manifest import (
    CandidateDailyCaptureManifestError,
    read_captured_trading_days,
    read_daily_capture_monitoring_summaries,
    write_daily_capture_monitoring_summary,
)
from backend.tests.p8x_fixtures import DAY_1, DAY_2, run_monitoring


def test_captured_days_read_from_capture_manifest(tmp_path):
    run_monitoring(tmp_path)
    captured = read_captured_trading_days(tmp_path / "captures.jsonl")
    assert captured == {DAY_1, DAY_2}


def test_captured_days_empty_when_missing(tmp_path):
    assert read_captured_trading_days(tmp_path / "nope.jsonl") == set()


def test_corrupt_capture_manifest_rejected(tmp_path):
    manifest = tmp_path / "captures.jsonl"
    manifest.write_text("{broken\n", encoding="utf-8")
    with pytest.raises(
        CandidateDailyCaptureManifestError, match="P8X_CAPTURE_MANIFEST_CORRUPT"
    ):
        read_captured_trading_days(manifest)


def test_summary_manifest_roundtrip_and_idempotent(tmp_path):
    summary = run_monitoring(tmp_path, summary_manifest_path=None)
    manifest = tmp_path / "summaries.jsonl"
    write_daily_capture_monitoring_summary(manifest, summary)
    write_daily_capture_monitoring_summary(manifest, summary)
    stored = read_daily_capture_monitoring_summaries(manifest)
    assert len(stored) == 1 and stored[0].summary_id == summary.summary_id


def test_summary_manifest_conflict(tmp_path):
    summary = run_monitoring(tmp_path, summary_manifest_path=None)
    manifest = tmp_path / "summaries.jsonl"
    forged = {
        "schema_version": "p8x.v1",
        "daily_capture_monitoring_summary": {
            "summary_id": summary.summary_id,
            "output_fingerprint": "0" * 64,
        },
    }
    manifest.write_text(json.dumps(forged) + "\n", encoding="utf-8")
    with pytest.raises(
        CandidateDailyCaptureManifestError, match="P8X_MANIFEST_IDEMPOTENCY_CONFLICT"
    ):
        write_daily_capture_monitoring_summary(manifest, summary)


def test_summary_manifest_corrupt_row_rejected(tmp_path):
    summary = run_monitoring(tmp_path, summary_manifest_path=None)
    manifest = tmp_path / "summaries.jsonl"
    write_daily_capture_monitoring_summary(manifest, summary)
    document = json.loads(manifest.read_text(encoding="utf-8"))
    document["daily_capture_monitoring_summary"]["captured_count"] = 99
    manifest.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(CandidateDailyCaptureManifestError, match="P8X_MANIFEST_CORRUPT"):
        read_daily_capture_monitoring_summaries(manifest)
