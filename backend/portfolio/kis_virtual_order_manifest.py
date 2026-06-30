"""Append-only, idempotent, secret-safe P7A order boundary manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_order_contracts import (
    assert_virtual_order_decision_safe,
    export_virtual_order_json,
)
from backend.portfolio.kis_virtual_order_models import VirtualOrderBoundaryDecision


class VirtualOrderManifestError(RuntimeError):
    """Raised when a P7A boundary decision cannot be written safely."""


def build_virtual_order_manifest_entry(
    decision: VirtualOrderBoundaryDecision,
) -> dict[str, Any]:
    try:
        return export_virtual_order_json(decision)
    except Exception as exc:
        raise VirtualOrderManifestError("VIRTUAL_ORDER_MANIFEST_UNSAFE") from exc


def write_virtual_order_manifest(
    path: str | Path,
    decision: VirtualOrderBoundaryDecision,
) -> Path:
    """Append once by decision_id; identical reruns do not duplicate evidence."""
    try:
        assert_virtual_order_decision_safe(decision)
    except Exception as exc:
        raise VirtualOrderManifestError("VIRTUAL_ORDER_MANIFEST_UNSAFE") from exc

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_virtual_order_manifest_entry(decision)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualOrderManifestError("VIRTUAL_ORDER_MANIFEST_CORRUPT") from exc
            record = existing.get("kis_virtual_order_boundary", {})
            if record.get("decision_id") != decision.decision_id:
                continue
            if record.get("output_fingerprint") != decision.output_fingerprint:
                raise VirtualOrderManifestError(
                    "VIRTUAL_ORDER_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
