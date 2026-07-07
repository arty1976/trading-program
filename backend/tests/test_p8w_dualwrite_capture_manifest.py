from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_dualwrite_capture_manifest import (
    CandidateDualwriteCaptureManifestError,
    write_dualwrite_capture_manifest,
)
from backend.tests.p8w_fixtures import engine_legacy_scores, capture_rows, run_capture


def test_write_and_idempotent_replay(tmp_path):
    manifest = tmp_path / "captures.jsonl"
    evidence, _ = run_capture(tmp_path)
    write_dualwrite_capture_manifest(manifest, evidence)
    write_dualwrite_capture_manifest(manifest, evidence)
    lines = [
        line
        for line in manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 1
    record = json.loads(lines[0])["p5c_dualwrite_capture"]
    assert record["capture_id"] == evidence.capture_id


def test_duplicate_day_rejected(tmp_path):
    manifest = tmp_path / "captures.jsonl"
    evidence, _ = run_capture(tmp_path)
    write_dualwrite_capture_manifest(manifest, evidence)
    # a different capture (engine-output source) for the same day must conflict
    other, _ = run_capture(
        tmp_path,
        store_path=tmp_path / "store2.jsonl",
        report_path=tmp_path / "reports2.jsonl",
        legacy_scores=engine_legacy_scores(capture_rows()),
    )
    assert other.capture_id != evidence.capture_id
    with pytest.raises(
        CandidateDualwriteCaptureManifestError, match="P8W_MANIFEST_DUPLICATE_DAY"
    ):
        write_dualwrite_capture_manifest(manifest, other)


def test_corrupt_manifest_rejected(tmp_path):
    manifest = tmp_path / "captures.jsonl"
    manifest.write_text("{broken\n", encoding="utf-8")
    evidence, _ = run_capture(tmp_path)
    with pytest.raises(
        CandidateDualwriteCaptureManifestError, match="P8W_MANIFEST_CORRUPT"
    ):
        write_dualwrite_capture_manifest(manifest, evidence)


def test_same_id_different_fingerprint_conflicts(tmp_path):
    manifest = tmp_path / "captures.jsonl"
    evidence, _ = run_capture(tmp_path)
    forged = {
        "schema_version": "p8w.v1",
        "p5c_dualwrite_capture": {
            "capture_id": evidence.capture_id,
            "as_of_date": evidence.as_of_date.isoformat(),
            "output_fingerprint": "0" * 64,
        },
    }
    manifest.write_text(json.dumps(forged) + "\n", encoding="utf-8")
    with pytest.raises(
        CandidateDualwriteCaptureManifestError, match="P8W_MANIFEST_IDEMPOTENCY_CONFLICT"
    ):
        write_dualwrite_capture_manifest(manifest, evidence)
