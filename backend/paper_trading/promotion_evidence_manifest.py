"""Append-only, idempotent, secret-safe P6G promotion evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.paper_trading.promotion_evidence_contracts import (
    assert_evidence_bundle_safe,
    export_evidence_json,
)
from backend.paper_trading.promotion_evidence_models import (
    PromotionEvidencePack,
    VirtualReadinessDecision,
)


class PromotionEvidenceManifestError(RuntimeError):
    """Raised when P6G evidence cannot be written safely."""


def build_promotion_evidence_manifest_entry(
    pack: PromotionEvidencePack,
    decision: VirtualReadinessDecision,
) -> dict[str, Any]:
    try:
        return export_evidence_json(pack, decision)
    except Exception as exc:
        raise PromotionEvidenceManifestError("PROMOTION_EVIDENCE_MANIFEST_UNSAFE") from exc


def write_promotion_evidence_manifest(
    path: str | Path,
    pack: PromotionEvidencePack,
    decision: VirtualReadinessDecision,
) -> Path:
    """Append once by pack_id; identical reruns do not duplicate JSONL evidence."""
    try:
        assert_evidence_bundle_safe(pack, decision)
    except Exception as exc:
        raise PromotionEvidenceManifestError("PROMOTION_EVIDENCE_MANIFEST_UNSAFE") from exc

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_promotion_evidence_manifest_entry(pack, decision)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PromotionEvidenceManifestError(
                    "PROMOTION_EVIDENCE_MANIFEST_CORRUPT"
                ) from exc
            existing_pack = existing.get("promotion_evidence_pack", {})
            if existing_pack.get("pack_id") != pack.pack_id:
                continue
            existing_decision = existing.get("virtual_readiness_decision", {})
            if (
                existing_pack.get("output_fingerprint") != pack.output_fingerprint
                or existing_decision.get("output_fingerprint")
                != decision.output_fingerprint
            ):
                raise PromotionEvidenceManifestError(
                    "PROMOTION_EVIDENCE_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
