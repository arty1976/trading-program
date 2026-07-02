"""Append-only, idempotent P8A design evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_live_gate_design_contracts import (
    assert_live_gate_design_safe,
    export_live_gate_design_json,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
)


class VirtualLiveGateDesignManifestError(RuntimeError):
    """Raised when a P8A manifest is unsafe, corrupt, or conflicting."""


def build_live_gate_design_manifest_entry(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> dict[str, Any]:
    try:
        return export_live_gate_design_json(evidence)
    except Exception as exc:
        raise VirtualLiveGateDesignManifestError("P8A_MANIFEST_UNSAFE") from exc


def write_live_gate_design_manifest(
    path: str | Path,
    evidence: KisVirtualLiveGateDesignEvidence,
) -> Path:
    try:
        assert_live_gate_design_safe(evidence)
    except Exception as exc:
        raise VirtualLiveGateDesignManifestError("P8A_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_live_gate_design_manifest_entry(evidence)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualLiveGateDesignManifestError(
                    "P8A_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_live_gate_design", {})
            if record.get("design_id") != evidence.design_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise VirtualLiveGateDesignManifestError(
                    "P8A_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
