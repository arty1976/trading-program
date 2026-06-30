from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_order_manifest import (
    VirtualOrderManifestError,
    write_virtual_order_manifest,
)
from backend.portfolio.kis_virtual_order_models import VirtualOrderSide
from backend.tests.p7a_fixtures import decision


def test_manifest_appends_once_and_is_idempotent(tmp_path):
    item = decision()
    path = tmp_path / "kis_virtual_order_manifest.jsonl"
    write_virtual_order_manifest(path, item)
    write_virtual_order_manifest(path, item)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1


def test_manifest_detects_idempotency_conflict(tmp_path):
    item = decision()
    path = tmp_path / "kis_virtual_order_manifest.jsonl"
    write_virtual_order_manifest(path, item)
    forged = path.read_text(encoding="utf-8").replace(item.output_fingerprint, "f" * 64, 1)
    path.write_text(forged, encoding="utf-8", newline="\n")
    with pytest.raises(VirtualOrderManifestError) as exc:
        write_virtual_order_manifest(path, item)
    assert "IDEMPOTENCY_CONFLICT" in str(exc.value)


def test_manifest_detects_corruption(tmp_path):
    path = tmp_path / "kis_virtual_order_manifest.jsonl"
    path.write_text("not-json\n", encoding="utf-8", newline="\n")
    with pytest.raises(VirtualOrderManifestError):
        write_virtual_order_manifest(path, decision())


def test_manifest_separates_distinct_decisions(tmp_path):
    blocked = decision()
    rejected = decision(side=VirtualOrderSide.BUY, quantity=100, price="1000000")
    assert blocked.decision_id != rejected.decision_id
    path = tmp_path / "kis_virtual_order_manifest.jsonl"
    write_virtual_order_manifest(path, blocked)
    write_virtual_order_manifest(path, rejected)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
