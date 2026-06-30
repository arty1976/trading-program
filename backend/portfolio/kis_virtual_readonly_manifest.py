"""Append-only, idempotent, secret-safe P6H smoke evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_readonly_contracts import (
    assert_kis_virtual_readonly_safe,
    export_smoke_evidence_json,
)
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlySmokeResult


class KisVirtualReadonlyManifestError(RuntimeError):
    """Raised when P6H smoke evidence cannot be written safely."""


def build_smoke_manifest_entry(result: KisVirtualReadonlySmokeResult) -> dict[str, Any]:
    try:
        return export_smoke_evidence_json(result)
    except Exception as exc:
        raise KisVirtualReadonlyManifestError("KIS_VIRTUAL_READONLY_MANIFEST_UNSAFE") from exc


def write_smoke_manifest(
    path: str | Path,
    result: KisVirtualReadonlySmokeResult,
) -> Path:
    """Append once by result_id; identical reruns do not duplicate JSONL evidence."""
    try:
        assert_kis_virtual_readonly_safe(result)
    except Exception as exc:
        raise KisVirtualReadonlyManifestError("KIS_VIRTUAL_READONLY_MANIFEST_UNSAFE") from exc

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_smoke_manifest_entry(result)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise KisVirtualReadonlyManifestError(
                    "KIS_VIRTUAL_READONLY_MANIFEST_CORRUPT"
                ) from exc
            existing_result = existing.get("kis_virtual_readonly_smoke", {})
            if existing_result.get("result_id") != result.result_id:
                continue
            if existing_result.get("output_fingerprint") != result.output_fingerprint:
                raise KisVirtualReadonlyManifestError(
                    "KIS_VIRTUAL_READONLY_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
