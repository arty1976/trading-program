from __future__ import annotations

import asyncio

import pytest

from backend.portfolio.kis_virtual_readonly_manifest import (
    KisVirtualReadonlyManifestError,
    write_smoke_manifest,
)
from backend.portfolio.kis_virtual_readonly_smoke import run_kis_virtual_readonly_smoke
from backend.tests.p6h_fixtures import AS_OF, NOW, kis_readout, ready_decision


def _fixture_result():
    return asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=ready_decision(),
            now=NOW,
            as_of_date=AS_OF,
            fixture_readout=kis_readout(),
        )
    )


class _FakeSource:
    environment = "virtual"

    async def read_positions(self):
        return [{"symbol": "005930", "held_shares": 10}]

    async def read_open_orders(self):
        return []


def _real_result():
    return asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=ready_decision(),
            now=NOW,
            as_of_date=AS_OF,
            query_source=_FakeSource(),
            confirm_real_smoke=True,
        )
    )


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    result = _fixture_result()
    path = tmp_path / "kis_virtual_readonly_manifest.jsonl"
    write_smoke_manifest(path, result)
    write_smoke_manifest(path, result)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    result = _fixture_result()
    path = tmp_path / "kis_virtual_readonly_manifest.jsonl"
    write_smoke_manifest(path, result)
    forged = path.read_text(encoding="utf-8").replace(result.output_fingerprint, "f" * 64, 1)
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(KisVirtualReadonlyManifestError) as exc:
        write_smoke_manifest(path, result)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    result = _fixture_result()
    path = tmp_path / "kis_virtual_readonly_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(KisVirtualReadonlyManifestError) as exc:
        write_smoke_manifest(path, result)
    assert "CORRUPT" in str(exc.value)


def test_manifest_separates_distinct_results(tmp_path):
    fixture = _fixture_result()
    real = _real_result()
    assert fixture.result_id != real.result_id
    path = tmp_path / "kis_virtual_readonly_manifest.jsonl"
    write_smoke_manifest(path, fixture)
    write_smoke_manifest(path, real)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
