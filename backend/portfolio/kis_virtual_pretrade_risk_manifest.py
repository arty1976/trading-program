"""Append-only, idempotent P8E pre-trade risk evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    assert_pretrade_risk_evidence_safe,
    export_pretrade_risk_json,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    KisVirtualPretradeRiskEvidence,
)


class VirtualPretradeRiskManifestError(RuntimeError):
    """Raised when a P8E manifest is unsafe, corrupt, or conflicting."""


def build_pretrade_risk_manifest_entry(
    evidence: KisVirtualPretradeRiskEvidence,
) -> dict[str, Any]:
    try:
        return export_pretrade_risk_json(evidence)
    except Exception as exc:
        raise VirtualPretradeRiskManifestError("P8E_MANIFEST_UNSAFE") from exc


def write_pretrade_risk_manifest(
    path: str | Path,
    evidence: KisVirtualPretradeRiskEvidence,
) -> Path:
    try:
        assert_pretrade_risk_evidence_safe(evidence)
    except Exception as exc:
        raise VirtualPretradeRiskManifestError("P8E_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_pretrade_risk_manifest_entry(evidence)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualPretradeRiskManifestError(
                    "P8E_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_pretrade_risk", {})
            if record.get("pretrade_risk_id") != evidence.pretrade_risk_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise VirtualPretradeRiskManifestError(
                    "P8E_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
