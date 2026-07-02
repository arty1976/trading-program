"""P7J operator review, revocation, and supersession services."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunReadinessReview,
    MultirunReadinessRevocation,
    MultirunReadinessSupersession,
    MultirunReviewDecision,
    StoredMultirunReadiness,
)
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository


async def submit_multirun_review(repository: VirtualMultirunRepository, *, readiness_id: str, operator_name: str, decision: MultirunReviewDecision | str, reason: str, now: datetime) -> MultirunReadinessReview:
    return await repository.record_review(readiness_id, operator_name=operator_name, decision=decision, reason=reason, now=now)


async def revoke_multirun_readiness(repository: VirtualMultirunRepository, *, readiness_id: str, operator_name: str, reason: str, now: datetime) -> MultirunReadinessRevocation:
    return await repository.record_revocation(readiness_id, operator_name=operator_name, reason=reason, now=now)


async def supersede_multirun_readiness(repository: VirtualMultirunRepository, *, old_readiness_id: str, new_readiness_id: str, operator_name: str, reason: str, now: datetime) -> MultirunReadinessSupersession:
    return await repository.record_supersession(old_readiness_id, new_readiness_id, operator_name=operator_name, reason=reason, now=now)


def summarize_multirun_readiness(stored: StoredMultirunReadiness) -> dict[str, Any]:
    return {
        "readiness_id": stored.evidence.readiness_id,
        "source_status": stored.evidence.status.value,
        "readiness_status": stored.readiness_status.value,
        "approved_count": sum(item.decision is MultirunReviewDecision.APPROVED for item in stored.reviews),
        "rejected_count": sum(item.decision is MultirunReviewDecision.REJECTED for item in stored.reviews),
        "revoked": bool(stored.revocations),
        "superseded": stored.superseded_by is not None,
        "virtual_execution_allowed": False,
        "submitted": False,
        "oms_submit_attempted": False,
    }
