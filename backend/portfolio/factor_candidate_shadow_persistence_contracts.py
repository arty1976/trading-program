"""P8O fail-closed candidate shadow persistence contracts."""

from __future__ import annotations

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_evidence_safe,
)
from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
    factor_candidate_shadow_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    StoredCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    CandidateShadowRolloutPolicy,
    evaluate_rollout_status,
)


class CandidateShadowPersistenceContractError(RuntimeError):
    """Raised when persisted P8O evidence is unsafe or inconsistent."""


def assert_candidate_shadow_persistable(
    evidence: FactorCandidateShadowEvidence,
) -> None:
    try:
        assert_candidate_shadow_evidence_safe(evidence)
        validated = FactorCandidateShadowEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise CandidateShadowPersistenceContractError(
            "P8O_SHADOW_EVIDENCE_UNSAFE"
        ) from exc
    if factor_candidate_shadow_fingerprint(validated) != validated.output_fingerprint:
        raise CandidateShadowPersistenceContractError(
            "P8O_SHADOW_FINGERPRINT_MISMATCH"
        )


def evaluate_candidate_shadow_persistence_status(
    evidence: FactorCandidateShadowEvidence,
    stored: StoredCandidateShadowEvidence,
    *,
    policy: CandidateShadowRolloutPolicy | None = None,
) -> CandidateShadowPersistenceStatus:
    return evaluate_rollout_status(evidence, stored.reviews, policy=policy)


def assert_candidate_shadow_rollout_ready(
    stored: StoredCandidateShadowEvidence,
    *,
    policy: CandidateShadowRolloutPolicy | None = None,
) -> None:
    assert_candidate_shadow_persistable(stored.evidence)
    status = evaluate_rollout_status(
        stored.evidence, stored.reviews, policy=policy
    )
    if stored.evidence_status is not status:
        raise CandidateShadowPersistenceContractError(
            "P8O_LIFECYCLE_STATUS_MISMATCH"
        )
    if status is not CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE:
        raise CandidateShadowPersistenceContractError(
            "P8O_DOWNSTREAM_NOT_READY"
        )
