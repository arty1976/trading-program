"""Append-only JSONL manifest of P9D confirm transition-apply evidence.

Every apply attempt -- blocked or applied -- is recorded so the decision that
closed (or refused to close) the shadow dual-write experiment is auditable. Rows
are re-validated and re-fingerprinted on read, and appending the same ``apply_id``
twice with a different fingerprint fails closed.
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    assert_confirm_transition_apply_safe,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)


class CandidateConfirmTransitionManifestError(RuntimeError):
    """Raised when the P9D apply manifest is unsafe, corrupt, or conflicting."""


def read_confirm_transition_apply_manifest(
    path: str | Path,
) -> list[ConfirmTransitionApplyEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    records: list[ConfirmTransitionApplyEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["confirm_transition_apply"]
            evidence = ConfirmTransitionApplyEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateConfirmTransitionManifestError(
                "P9D_MANIFEST_CORRUPT"
            ) from exc
        try:
            assert_confirm_transition_apply_safe(evidence)
        except Exception as exc:
            raise CandidateConfirmTransitionManifestError("P9D_MANIFEST_UNSAFE") from exc
        records.append(evidence)
    return records


def append_confirm_transition_apply_evidence(
    path: str | Path,
    evidence: ConfirmTransitionApplyEvidence,
) -> Path:
    try:
        assert_confirm_transition_apply_safe(evidence)
    except Exception as exc:
        raise CandidateConfirmTransitionManifestError("P9D_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    for existing in read_confirm_transition_apply_manifest(target):
        if existing.apply_id != evidence.apply_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateConfirmTransitionManifestError(
                "P9D_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        return target
    from backend.portfolio.factor_candidate_confirm_transition_export import (
        export_confirm_transition_apply_json,
    )

    entry = export_confirm_transition_apply_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def read_applied_confirm_transition_ids(path: str | Path) -> list[str]:
    """Every CRAT transition this manifest records P9D as having appended."""
    return [
        evidence.applied_transition_id
        for evidence in read_confirm_transition_apply_manifest(path)
        if evidence.applied_transition_id is not None
    ]
