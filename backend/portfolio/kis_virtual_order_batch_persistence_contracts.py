"""P7E persistence and downstream-readiness contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_order_batch_contracts import (
    assert_virtual_order_batch_safe,
)
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
    VirtualOrderBatchSource,
    VirtualOrderBatchStatus,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchPersistenceReadiness,
    BatchReplayStatus,
    BatchReviewDecision,
    StoredVirtualOrderBatch,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


class VirtualOrderBatchPersistenceContractError(RuntimeError):
    """Raised when durable batch evidence is unsafe or not downstream-ready."""


def assert_batch_persistable(batch: VirtualOrderBatch) -> None:
    try:
        assert_virtual_order_batch_safe(batch)
        assert_virtual_order_safe(batch.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOrderBatchPersistenceContractError("P7E_BATCH_UNSAFE") from exc
    if batch.impact.impact_fingerprint != batch.impact.replay_fingerprint:
        raise VirtualOrderBatchPersistenceContractError(
            "P7E_IMPACT_REPLAY_FINGERPRINT_MISMATCH"
        )
    if any(
        (
            batch.submitted,
            batch.order_endpoint_called,
            batch.signing_endpoint_called,
            batch.cash_order_endpoint_called,
            batch.oms_submit_attempted,
            batch.live_auto_enabled,
            batch.kis_real_order_enabled,
        )
    ):
        raise VirtualOrderBatchPersistenceContractError(
            "P7E_EXECUTION_FLAG_FORBIDDEN"
        )


def evaluate_persisted_batch_readiness(
    stored: StoredVirtualOrderBatch,
) -> BatchPersistenceReadiness:
    try:
        assert_virtual_order_safe(stored.model_dump(mode="json"))
    except ValueError:
        return BatchPersistenceReadiness.UNSAFE
    if stored.replay_audit.status is not BatchReplayStatus.PASS:
        return BatchPersistenceReadiness.FAIL
    if stored.batch.status is VirtualOrderBatchStatus.REJECTED:
        return BatchPersistenceReadiness.FAIL
    if any(review.decision is BatchReviewDecision.REJECTED for review in stored.reviews):
        return BatchPersistenceReadiness.FAIL
    if not any(
        review.decision is BatchReviewDecision.APPROVED for review in stored.reviews
    ):
        return BatchPersistenceReadiness.NOT_READY
    if stored.batch.source is VirtualOrderBatchSource.P7A_INTENTS:
        return BatchPersistenceReadiness.REVIEW_ONLY
    if not stored.batch.downstream_ready:
        return BatchPersistenceReadiness.FAIL
    return BatchPersistenceReadiness.READY


def assert_persisted_batch_downstream_ready(stored: StoredVirtualOrderBatch) -> None:
    outcome = evaluate_persisted_batch_readiness(stored)
    if outcome is not BatchPersistenceReadiness.READY:
        raise VirtualOrderBatchPersistenceContractError(
            f"P7E_BATCH_NOT_READY:{outcome.value}"
        )
