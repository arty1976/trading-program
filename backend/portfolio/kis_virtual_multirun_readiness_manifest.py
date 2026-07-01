"""Append-only idempotent P7I readiness evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_multirun_readiness_contracts import (
    assert_multirun_readiness_safe,
    export_multirun_readiness_json,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
)


class VirtualMultirunReadinessManifestError(RuntimeError):
    """Raised when a P7I manifest is unsafe, corrupt, or conflicting."""


def build_multirun_readiness_manifest_entry(
    evidence: KisVirtualMultirunReadinessEvidence,
) -> dict[str, Any]:
    try:
        return export_multirun_readiness_json(evidence)
    except Exception as exc:
        raise VirtualMultirunReadinessManifestError("P7I_MANIFEST_UNSAFE") from exc


def write_multirun_readiness_manifest(
    path: str | Path,
    evidence: KisVirtualMultirunReadinessEvidence,
) -> Path:
    try:
        assert_multirun_readiness_safe(evidence)
    except Exception as exc:
        raise VirtualMultirunReadinessManifestError("P7I_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_multirun_readiness_manifest_entry(evidence)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualMultirunReadinessManifestError(
                    "P7I_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_multirun_readiness", {})
            if record.get("readiness_id") != evidence.readiness_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise VirtualMultirunReadinessManifestError(
                    "P7I_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
