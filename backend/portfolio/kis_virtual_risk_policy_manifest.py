"""Append-only, idempotent P8C risk policy evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_risk_policy_contracts import (
    assert_risk_policy_evidence_safe,
    export_risk_policy_json,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    KisVirtualRiskPolicyEvidence,
)


class VirtualRiskPolicyManifestError(RuntimeError):
    """Raised when a P8C manifest is unsafe, corrupt, or conflicting."""


def build_risk_policy_manifest_entry(
    evidence: KisVirtualRiskPolicyEvidence,
) -> dict[str, Any]:
    try:
        return export_risk_policy_json(evidence)
    except Exception as exc:
        raise VirtualRiskPolicyManifestError("P8C_MANIFEST_UNSAFE") from exc


def write_risk_policy_manifest(
    path: str | Path,
    evidence: KisVirtualRiskPolicyEvidence,
) -> Path:
    try:
        assert_risk_policy_evidence_safe(evidence)
    except Exception as exc:
        raise VirtualRiskPolicyManifestError("P8C_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_risk_policy_manifest_entry(evidence)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualRiskPolicyManifestError(
                    "P8C_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_risk_policy", {})
            if record.get("risk_policy_id") != evidence.risk_policy_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise VirtualRiskPolicyManifestError(
                    "P8C_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
