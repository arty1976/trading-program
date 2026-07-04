"""Append-only idempotent JSONL manifest for P8Q canary design evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_safe,
)
from backend.portfolio.factor_candidate_canary_export import (
    export_candidate_scoring_canary_json,
)
from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanEvidence,
)


class CandidateScoringCanaryManifestError(RuntimeError):
    """Raised when a P8Q manifest is unsafe, corrupt, or conflicting."""


def write_candidate_scoring_canary_manifest(
    path: str | Path,
    evidence: CandidateScoringCanaryPlanEvidence,
) -> Path:
    try:
        assert_candidate_scoring_canary_safe(evidence)
        entry = export_candidate_scoring_canary_json(evidence)
    except Exception as exc:
        raise CandidateScoringCanaryManifestError("P8Q_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except (json.JSONDecodeError, TypeError) as exc:
                raise CandidateScoringCanaryManifestError("P8Q_MANIFEST_CORRUPT") from exc
            record = document.get("candidate_scoring_canary_plan")
            if not isinstance(record, dict):
                raise CandidateScoringCanaryManifestError("P8Q_MANIFEST_CORRUPT")
            if record.get("plan_id") != evidence.plan_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise CandidateScoringCanaryManifestError(
                    "P8Q_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
