from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_actual_smoke_manifest import (
    KisVirtualActualSmokeManifestError,
    write_actual_smoke_manifest,
)
from backend.tests.p6j_fixtures import FakeReadOnlySource, pass_result, run_actual


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    result = pass_result()
    path = tmp_path / "kis_virtual_actual_smoke_manifest.jsonl"
    write_actual_smoke_manifest(path, result)
    write_actual_smoke_manifest(path, result)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    result = pass_result()
    path = tmp_path / "kis_virtual_actual_smoke_manifest.jsonl"
    write_actual_smoke_manifest(path, result)
    forged = path.read_text(encoding="utf-8").replace(result.output_fingerprint, "f" * 64, 1)
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(KisVirtualActualSmokeManifestError) as exc:
        write_actual_smoke_manifest(path, result)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    result = pass_result()
    path = tmp_path / "kis_virtual_actual_smoke_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(KisVirtualActualSmokeManifestError) as exc:
        write_actual_smoke_manifest(path, result)
    assert "CORRUPT" in str(exc.value)


def test_manifest_records_failure_evidence(tmp_path):
    failed = run_actual(
        query_source=FakeReadOnlySource(positions=[], open_orders=[]),
        approved=True,
        confirmed=True,
    )
    path = tmp_path / "kis_virtual_actual_smoke_manifest.jsonl"
    write_actual_smoke_manifest(path, failed)
    pass_evidence = pass_result()
    write_actual_smoke_manifest(path, pass_evidence)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
