"""P8I fail-closed backtest / walk-forward persistence contracts."""

from __future__ import annotations

from backend.backtest.models import (
    BacktestResult,
    assert_backtest_safe,
    backtest_result_fingerprint,
)
from backend.backtest.walkforward_models import (
    WalkForwardEvidence,
    WalkForwardStatus,
    assert_walkforward_safe,
    walkforward_evidence_fingerprint,
)
from backend.backtest.persistence_models import (
    StoredWalkForwardEvidence,
    WalkForwardPersistenceStatus,
    WalkForwardReview,
    WalkForwardReviewDecision,
)


class BacktestPersistenceContractError(RuntimeError):
    """Raised when persisted P8I evidence is unsafe or inconsistent."""


def assert_backtest_result_persistable(result: BacktestResult) -> None:
    try:
        assert_backtest_safe(result)
        validated = BacktestResult.model_validate(result.model_dump(mode="python"))
    except Exception as exc:
        raise BacktestPersistenceContractError("P8I_BACKTEST_RESULT_UNSAFE") from exc
    if backtest_result_fingerprint(validated) != validated.output_fingerprint:
        raise BacktestPersistenceContractError("P8I_BACKTEST_FINGERPRINT_MISMATCH")


def assert_walkforward_evidence_persistable(evidence: WalkForwardEvidence) -> None:
    try:
        assert_walkforward_safe(evidence)
        validated = WalkForwardEvidence.model_validate(evidence.model_dump(mode="python"))
    except Exception as exc:
        raise BacktestPersistenceContractError("P8I_WALKFORWARD_UNSAFE") from exc
    if walkforward_evidence_fingerprint(validated) != validated.output_fingerprint:
        raise BacktestPersistenceContractError("P8I_WALKFORWARD_FINGERPRINT_MISMATCH")


def evaluate_walkforward_persistence_status(
    evidence: WalkForwardEvidence,
    reviews: list[WalkForwardReview],
) -> WalkForwardPersistenceStatus:
    if evidence.status in (WalkForwardStatus.FRAGILE, WalkForwardStatus.FAIL) or any(
        item.decision is WalkForwardReviewDecision.REJECTED for item in reviews
    ):
        return WalkForwardPersistenceStatus.FAIL
    if evidence.status is WalkForwardStatus.ROBUST and any(
        item.decision is WalkForwardReviewDecision.APPROVED for item in reviews
    ):
        return WalkForwardPersistenceStatus.PROMOTION_CANDIDATE
    return WalkForwardPersistenceStatus.NOT_READY


def assert_walkforward_promotion_ready(stored: StoredWalkForwardEvidence) -> None:
    assert_walkforward_evidence_persistable(stored.evidence)
    expected = evaluate_walkforward_persistence_status(stored.evidence, stored.reviews)
    if stored.evidence_status is not expected:
        raise BacktestPersistenceContractError("P8I_LIFECYCLE_STATUS_MISMATCH")
    if expected is not WalkForwardPersistenceStatus.PROMOTION_CANDIDATE:
        raise BacktestPersistenceContractError("P8I_DOWNSTREAM_NOT_READY")


# Compatibility alias for callers that name the boundary by downstream intent.
assert_walkforward_downstream_ready = assert_walkforward_promotion_ready
