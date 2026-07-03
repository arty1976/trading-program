"""Append-only idempotent JSONL manifest for P8P evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_shadow_multiday_contracts import (
    assert_candidate_shadow_multiday_safe,
)
from backend.portfolio.factor_candidate_shadow_multiday_export import (
    export_candidate_shadow_multiday_json,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayEvidence,
)


class CandidateShadowMultidayManifestError(RuntimeError):
    """Raised when a P8P manifest is unsafe, corrupt, or conflicting."""


def write_candidate_shadow_multiday_manifest(
    path: str | Path,
    evidence: CandidateShadowMultidayEvidence,
) -> Path:
    try:
        assert_candidate_shadow_multiday_safe(evidence)
        entry = export_candidate_shadow_multiday_json(evidence)
    except Exception as exc:
        raise CandidateShadowMultidayManifestError("P8P_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except (json.JSONDecodeError, TypeError) as exc:
                raise CandidateShadowMultidayManifestError("P8P_MANIFEST_CORRUPT") from exc
            record = document.get("candidate_shadow_multiday_aggregation")
            if not isinstance(record, dict):
                raise CandidateShadowMultidayManifestError("P8P_MANIFEST_CORRUPT")
            if record.get("aggregation_id") != evidence.aggregation_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise CandidateShadowMultidayManifestError(
                    "P8P_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
