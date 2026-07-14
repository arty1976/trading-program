"""Append-only JSONL manifest of P9S ACTIVATE_SHADOW transition-apply evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_activate_shadow_transition_contracts import (
    assert_activate_shadow_transition_apply_safe,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
)


class CandidateActivateShadowTransitionManifestError(RuntimeError):
    """Raised when the P9S apply manifest is unsafe, corrupt, or conflicting."""


def read_activate_shadow_transition_apply_manifest(
    path: str | Path,
) -> list[ShadowActivationTransitionApplyEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    records: list[ShadowActivationTransitionApplyEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["activate_shadow_transition_apply"]
            evidence = ShadowActivationTransitionApplyEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateActivateShadowTransitionManifestError(
                "P9S_MANIFEST_CORRUPT"
            ) from exc
        try:
            assert_activate_shadow_transition_apply_safe(evidence)
        except Exception as exc:
            raise CandidateActivateShadowTransitionManifestError(
                "P9S_MANIFEST_UNSAFE"
            ) from exc
        records.append(evidence)
    return records


def append_activate_shadow_transition_apply_evidence(
    path: str | Path,
    evidence: ShadowActivationTransitionApplyEvidence,
) -> Path:
    try:
        assert_activate_shadow_transition_apply_safe(evidence)
    except Exception as exc:
        raise CandidateActivateShadowTransitionManifestError(
            "P9S_MANIFEST_UNSAFE"
        ) from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    for existing in read_activate_shadow_transition_apply_manifest(target):
        if existing.apply_id != evidence.apply_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateActivateShadowTransitionManifestError(
                "P9S_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        return target
    from backend.portfolio.factor_candidate_activate_shadow_transition_export import (
        export_activate_shadow_transition_apply_json,
    )

    entry = export_activate_shadow_transition_apply_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def read_applied_activate_shadow_transition_ids(path: str | Path) -> list[str]:
    """Every CRAT transition this manifest records P9S as having appended."""
    return [
        evidence.applied_transition_id
        for evidence in read_activate_shadow_transition_apply_manifest(path)
        if evidence.applied_transition_id is not None
        and evidence.status
        is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
    ]
