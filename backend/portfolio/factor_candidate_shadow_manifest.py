"""Append-only JSONL manifest for P8N candidate shadow evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_evidence_safe,
    export_candidate_shadow_json,
)
from backend.portfolio.factor_candidate_shadow_models import FactorCandidateShadowEvidence


class FactorCandidateShadowManifestError(RuntimeError):
    """Raised when a P8N manifest is unsafe, corrupt, or conflicting."""


def write_candidate_shadow_manifest(
    path: str | Path, evidence: FactorCandidateShadowEvidence
) -> Path:
    try:
        assert_candidate_shadow_evidence_safe(evidence)
    except Exception as exc:
        raise FactorCandidateShadowManifestError("P8N_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError as exc:
                raise FactorCandidateShadowManifestError(
                    "P8N_MANIFEST_CORRUPT"
                ) from exc
            record = document.get("factor_candidate_shadow_validation", {})
            if record.get("validation_id") != evidence.validation_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise FactorCandidateShadowManifestError(
                    "P8N_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    serialized = json.dumps(
        export_candidate_shadow_json(evidence),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized + "\n")
    return target
