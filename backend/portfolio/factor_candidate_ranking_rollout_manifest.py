"""Append-only idempotent JSONL manifest for P8T ranking rollout gate evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_gate_safe,
)
from backend.portfolio.factor_candidate_ranking_rollout_export import (
    export_candidate_ranking_rollout_json,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)


class CandidateRankingRolloutManifestError(RuntimeError):
    """Raised when a P8T manifest is unsafe, corrupt, or conflicting."""


def write_candidate_ranking_rollout_manifest(
    path: str | Path,
    evidence: CandidateRankingRolloutGateEvidence,
) -> Path:
    try:
        assert_ranking_rollout_gate_safe(evidence)
        entry = export_candidate_ranking_rollout_json(evidence)
    except Exception as exc:
        raise CandidateRankingRolloutManifestError("P8T_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except (json.JSONDecodeError, TypeError) as exc:
                raise CandidateRankingRolloutManifestError("P8T_MANIFEST_CORRUPT") from exc
            record = document.get("candidate_ranking_rollout_gate")
            if not isinstance(record, dict):
                raise CandidateRankingRolloutManifestError("P8T_MANIFEST_CORRUPT")
            if record.get("gate_id") != evidence.gate_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise CandidateRankingRolloutManifestError(
                    "P8T_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
