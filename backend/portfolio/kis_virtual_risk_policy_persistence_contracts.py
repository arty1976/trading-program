"""P8D fail-closed versioned risk-policy persistence contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_risk_policy_contracts import (
    assert_risk_policy_evidence_safe,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    KisVirtualRiskPolicyEvidence,
    RiskPolicyStatus,
    kis_virtual_risk_policy_fingerprint,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyCheckRow,
    RiskPolicyPersistenceStatus,
    RiskPolicyReview,
    RiskPolicyReviewDecision,
    StoredRiskPolicy,
    risk_policy_check_rows,
)


class VirtualRiskPolicyPersistenceContractError(RuntimeError):
    """Raised when persisted P8D evidence is unsafe or inconsistent."""


def assert_risk_policy_persistable(
    evidence: KisVirtualRiskPolicyEvidence,
    *,
    expected_checks: list[RiskPolicyCheckRow] | None = None,
) -> list[RiskPolicyCheckRow]:
    try:
        assert_risk_policy_evidence_safe(evidence)
        validated = KisVirtualRiskPolicyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise VirtualRiskPolicyPersistenceContractError(
            "P8D_RISK_POLICY_UNSAFE"
        ) from exc
    if (
        kis_virtual_risk_policy_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise VirtualRiskPolicyPersistenceContractError(
            "P8D_OUTPUT_FINGERPRINT_MISMATCH"
        )
    actual = risk_policy_check_rows(validated.policy)
    if expected_checks is not None and (
        sorted(actual, key=lambda item: item.check_name)
        != sorted(expected_checks, key=lambda item: item.check_name)
    ):
        raise VirtualRiskPolicyPersistenceContractError(
            "P8D_CHECK_ROW_MISMATCH"
        )
    return actual


def evaluate_risk_policy_persistence_status(
    evidence: KisVirtualRiskPolicyEvidence,
    reviews: list[RiskPolicyReview],
    *,
    revoked: bool = False,
    superseded: bool = False,
) -> RiskPolicyPersistenceStatus:
    if revoked:
        return RiskPolicyPersistenceStatus.REVOKED
    if superseded:
        return RiskPolicyPersistenceStatus.SUPERSEDED
    if evidence.status is RiskPolicyStatus.FAIL or any(
        item.decision is RiskPolicyReviewDecision.REJECTED for item in reviews
    ):
        return RiskPolicyPersistenceStatus.FAIL
    if evidence.status is RiskPolicyStatus.RISK_POLICY_READY and any(
        item.decision is RiskPolicyReviewDecision.APPROVED for item in reviews
    ):
        return RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE
    return RiskPolicyPersistenceStatus.NOT_READY


def assert_risk_policy_active_ready(stored: StoredRiskPolicy) -> None:
    assert_risk_policy_persistable(
        stored.evidence, expected_checks=stored.checks
    )
    expected = evaluate_risk_policy_persistence_status(
        stored.evidence,
        stored.reviews,
        revoked=bool(stored.revocations),
        superseded=stored.superseded_by is not None,
    )
    if stored.policy_status is not expected:
        raise VirtualRiskPolicyPersistenceContractError(
            "P8D_LIFECYCLE_STATUS_MISMATCH"
        )
    if expected is not RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE:
        raise VirtualRiskPolicyPersistenceContractError(
            "P8D_DOWNSTREAM_NOT_READY"
        )


# Compatibility alias for callers that name the boundary by downstream intent.
assert_risk_policy_downstream_ready = assert_risk_policy_active_ready
