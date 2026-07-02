"""P8F fail-closed pre-trade risk evaluation persistence contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    assert_pretrade_risk_evidence_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    KisVirtualPretradeRiskEvidence,
    PretradeRiskStatus,
    kis_virtual_pretrade_risk_fingerprint,
)
from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    PretradeRiskPersistenceStatus,
    PretradeRiskReview,
    PretradeRiskReviewDecision,
    StoredPretradeRiskEvaluation,
)


class VirtualPretradeRiskPersistenceContractError(RuntimeError):
    """Raised when persisted P8F evidence is unsafe or inconsistent."""


def assert_pretrade_risk_persistable(
    evidence: KisVirtualPretradeRiskEvidence,
) -> None:
    try:
        assert_pretrade_risk_evidence_safe(evidence)
        validated = KisVirtualPretradeRiskEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise VirtualPretradeRiskPersistenceContractError(
            "P8F_PRETRADE_RISK_UNSAFE"
        ) from exc
    if (
        kis_virtual_pretrade_risk_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise VirtualPretradeRiskPersistenceContractError(
            "P8F_OUTPUT_FINGERPRINT_MISMATCH"
        )


def evaluate_pretrade_risk_persistence_status(
    evidence: KisVirtualPretradeRiskEvidence,
    reviews: list[PretradeRiskReview],
) -> PretradeRiskPersistenceStatus:
    if evidence.status is PretradeRiskStatus.FAIL or any(
        item.decision is PretradeRiskReviewDecision.REJECTED for item in reviews
    ):
        return PretradeRiskPersistenceStatus.FAIL
    if evidence.status is PretradeRiskStatus.RISK_PASS and any(
        item.decision is PretradeRiskReviewDecision.APPROVED for item in reviews
    ):
        return PretradeRiskPersistenceStatus.EXECUTION_REVIEW_CANDIDATE
    return PretradeRiskPersistenceStatus.NOT_READY


def assert_pretrade_risk_execution_review_ready(
    stored: StoredPretradeRiskEvaluation,
) -> None:
    assert_pretrade_risk_persistable(stored.evidence)
    expected = evaluate_pretrade_risk_persistence_status(
        stored.evidence, stored.reviews
    )
    if stored.evaluation_status is not expected:
        raise VirtualPretradeRiskPersistenceContractError(
            "P8F_LIFECYCLE_STATUS_MISMATCH"
        )
    if expected is not PretradeRiskPersistenceStatus.EXECUTION_REVIEW_CANDIDATE:
        raise VirtualPretradeRiskPersistenceContractError(
            "P8F_DOWNSTREAM_NOT_READY"
        )


# Compatibility alias for callers that name the boundary by downstream intent.
assert_pretrade_risk_downstream_ready = assert_pretrade_risk_execution_review_ready
