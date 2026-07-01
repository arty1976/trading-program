from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_order_batch_manifest import (
    VirtualOrderBatchManifestError,
    build_virtual_order_batch_manifest_entry,
    write_virtual_order_batch_manifest,
)
from backend.tests.p7d_fixtures import valid_batch


def test_manifest_entry_is_safe():
    entry = build_virtual_order_batch_manifest_entry(valid_batch())
    text = json.dumps(entry).lower()
    assert entry["kis_virtual_order_batch"]["submitted"] is False
    assert "broker_order_id" not in text
    assert "raw_payload" not in text


def test_manifest_append_is_idempotent(tmp_path):
    path = tmp_path / "batch.jsonl"
    batch = valid_batch()
    write_virtual_order_batch_manifest(path, batch)
    write_virtual_order_batch_manifest(path, batch)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_corrupt_manifest_fails_closed(tmp_path):
    path = tmp_path / "batch.jsonl"
    path.write_text("not-json\n", encoding="utf-8")
    with pytest.raises(VirtualOrderBatchManifestError, match="CORRUPT"):
        write_virtual_order_batch_manifest(path, valid_batch())
