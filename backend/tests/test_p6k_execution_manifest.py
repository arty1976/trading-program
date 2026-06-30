from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_execution_manifest import (
    KisVirtualExecutionManifestError,
    has_successful_execution,
    write_execution_manifest,
)
from backend.tests.p6k_fixtures import (
    CountingBuilder,
    FakeReadOnlySource,
    SMOKE_ID,
    pass_result,
    run_execution,
)


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    result = pass_result()
    path = tmp_path / "kis_virtual_execution_manifest.jsonl"
    write_execution_manifest(path, result)
    write_execution_manifest(path, result)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    result = pass_result()
    path = tmp_path / "kis_virtual_execution_manifest.jsonl"
    write_execution_manifest(path, result)
    forged = path.read_text(encoding="utf-8").replace(result.output_fingerprint, "f" * 64, 1)
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(KisVirtualExecutionManifestError) as exc:
        write_execution_manifest(path, result)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    path = tmp_path / "kis_virtual_execution_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(KisVirtualExecutionManifestError):
        write_execution_manifest(path, pass_result())


def test_has_successful_execution_tracks_pass(tmp_path):
    path = tmp_path / "kis_virtual_execution_manifest.jsonl"
    assert has_successful_execution(path, SMOKE_ID) is False
    # A failure must NOT count as a successful execution.
    failed = run_execution(build_source=CountingBuilder(FakeReadOnlySource(positions=[], open_orders=[])))
    write_execution_manifest(path, failed)
    assert has_successful_execution(path, SMOKE_ID) is False
    # A PASS must register.
    write_execution_manifest(path, pass_result())
    assert has_successful_execution(path, SMOKE_ID) is True
