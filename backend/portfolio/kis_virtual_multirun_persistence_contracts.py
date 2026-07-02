"""P7J fail-closed persistence and lifecycle contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_multirun_readiness_contracts import (
    assert_multirun_input_safe,
    assert_multirun_readiness_safe,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
    MultirunReadinessStatus,
    PaperRunReadinessInput,
)
from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunPersistenceStatus,
    MultirunReadinessReview,
    MultirunReviewDecision,
    StoredMultirunReadiness,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


class VirtualMultirunPersistenceContractError(RuntimeError):
    """Raised when P7J evidence or provenance is unsafe or inconsistent."""


def assert_multirun_persistable(
    evidence: KisVirtualMultirunReadinessEvidence,
    companions: list[PaperRunReadinessInput],
) -> None:
    try:
        assert_multirun_readiness_safe(evidence)
        for companion in companions:
            assert_multirun_input_safe(companion)
        assert_virtual_order_safe(
            {
                "evidence": evidence.model_dump(mode="json"),
                "companions": [item.model_dump(mode="json") for item in companions],
            }
        )
    except Exception as exc:
        raise VirtualMultirunPersistenceContractError("P7J_INPUT_UNSAFE") from exc
    if len(companions) != evidence.metrics.run_count:
        raise VirtualMultirunPersistenceContractError("P7J_RUN_COUNT_MISMATCH")
    if evidence.metrics.run_count < evidence.policy.min_ready_runs and (
        evidence.status is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY
    ):
        raise VirtualMultirunPersistenceContractError("P7J_MIN_READY_RUNS_MISMATCH")
    rebuilt = build_multirun_readiness(
        companions,
        policy=evidence.policy,
        now=evidence.generated_at,
    )
    if rebuilt.output_fingerprint != evidence.output_fingerprint:
        raise VirtualMultirunPersistenceContractError("P7J_PROVENANCE_REPLAY_MISMATCH")


def evaluate_multirun_persistence_status(
    evidence: KisVirtualMultirunReadinessEvidence,
    reviews: list[MultirunReadinessReview],
    *,
    revoked: bool = False,
    superseded: bool = False,
) -> MultirunPersistenceStatus:
    if revoked:
        return MultirunPersistenceStatus.REVOKED
    if superseded:
        return MultirunPersistenceStatus.SUPERSEDED
    if evidence.status is MultirunReadinessStatus.FAIL or any(
        review.decision is MultirunReviewDecision.REJECTED for review in reviews
    ):
        return MultirunPersistenceStatus.FAIL
    if (
        evidence.status is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY
        and any(
            review.decision is MultirunReviewDecision.APPROVED for review in reviews
        )
    ):
        return MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW
    return MultirunPersistenceStatus.NOT_READY


def assert_multirun_downstream_review_ready(stored: StoredMultirunReadiness) -> None:
    assert_multirun_persistable(stored.evidence, stored.run_companions)
    if (
        stored.readiness_status
        is not MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW
    ):
        raise VirtualMultirunPersistenceContractError("P7J_DOWNSTREAM_NOT_READY")
