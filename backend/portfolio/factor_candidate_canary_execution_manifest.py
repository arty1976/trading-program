"""Append-only JSONL manifest for P8R canary execution evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_canary_execution_contracts import assert_candidate_canary_execution_safe
from backend.portfolio.factor_candidate_canary_execution_export import export_candidate_canary_execution_json
from backend.portfolio.factor_candidate_canary_execution_models import CandidateScoringCanaryExecutionEvidence


class CandidateCanaryExecutionManifestError(RuntimeError):
    """Raised when a P8R manifest is unsafe, corrupt, or conflicting."""


def write_candidate_canary_execution_manifest(path: str | Path, evidence: CandidateScoringCanaryExecutionEvidence) -> Path:
    try:
        assert_candidate_canary_execution_safe(evidence)
        entry = export_candidate_canary_execution_json(evidence)
    except Exception as exc:
        raise CandidateCanaryExecutionManifestError("P8R_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except (json.JSONDecodeError, TypeError) as exc:
                raise CandidateCanaryExecutionManifestError("P8R_MANIFEST_CORRUPT") from exc
            record = document.get("candidate_scoring_canary_execution")
            if not isinstance(record, dict):
                raise CandidateCanaryExecutionManifestError("P8R_MANIFEST_CORRUPT")
            if record.get("execution_id") != evidence.execution_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise CandidateCanaryExecutionManifestError("P8R_MANIFEST_IDEMPOTENCY_CONFLICT")
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n")
    return target
