"""Append-only JSONL manifest of P9A rollback transition-apply evidence.

Every apply attempt -- blocked or applied -- is recorded so the decision that
advanced (or refused to advance) the P8U journal is auditable. Rows are
re-validated and re-fingerprinted on read, and appending the same ``apply_id``
twice with a different fingerprint fails closed.
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    assert_rollback_transition_apply_safe,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyEvidence,
)


class CandidateRollbackTransitionManifestError(RuntimeError):
    """Raised when the P9A apply manifest is unsafe, corrupt, or conflicting."""


def read_rollback_transition_apply_manifest(
    path: str | Path,
) -> list[RollbackTransitionApplyEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    records: list[RollbackTransitionApplyEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["rollback_transition_apply"]
            evidence = RollbackTransitionApplyEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateRollbackTransitionManifestError(
                "P9A_MANIFEST_CORRUPT"
            ) from exc
        try:
            assert_rollback_transition_apply_safe(evidence)
        except Exception as exc:
            raise CandidateRollbackTransitionManifestError(
                "P9A_MANIFEST_UNSAFE"
            ) from exc
        records.append(evidence)
    return records


def append_rollback_transition_apply_evidence(
    path: str | Path,
    evidence: RollbackTransitionApplyEvidence,
) -> Path:
    try:
        assert_rollback_transition_apply_safe(evidence)
    except Exception as exc:
        raise CandidateRollbackTransitionManifestError("P9A_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    for existing in read_rollback_transition_apply_manifest(target):
        if existing.apply_id != evidence.apply_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateRollbackTransitionManifestError(
                "P9A_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        return target
    from backend.portfolio.factor_candidate_rollback_transition_export import (
        export_rollback_transition_apply_json,
    )

    entry = export_rollback_transition_apply_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def read_applied_transition_ids(path: str | Path) -> list[str]:
    """Every CRAT transition this manifest records P9A as having appended."""
    return [
        evidence.applied_transition_id
        for evidence in read_rollback_transition_apply_manifest(path)
        if evidence.applied_transition_id is not None
    ]
