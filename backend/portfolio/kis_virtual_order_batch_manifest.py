"""Append-only, idempotent P7D batch evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_order_batch_contracts import (
    export_virtual_order_batch_json,
)
from backend.portfolio.kis_virtual_order_batch_models import VirtualOrderBatch


class VirtualOrderBatchManifestError(RuntimeError):
    """Raised when a batch manifest is unsafe, corrupt, or conflicting."""


def build_virtual_order_batch_manifest_entry(
    batch: VirtualOrderBatch,
) -> dict[str, Any]:
    try:
        return export_virtual_order_batch_json(batch)
    except Exception as exc:
        raise VirtualOrderBatchManifestError("P7D_BATCH_MANIFEST_UNSAFE") from exc


def write_virtual_order_batch_manifest(
    path: str | Path, batch: VirtualOrderBatch
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_virtual_order_batch_manifest_entry(batch)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualOrderBatchManifestError(
                    "P7D_BATCH_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_order_batch", {})
            if record.get("batch_id") != batch.batch_id:
                continue
            if record.get("output_fingerprint") != batch.output_fingerprint:
                raise VirtualOrderBatchManifestError(
                    "P7D_BATCH_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
