"""P8B operator review, revocation, supersession, and status services."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignReview,
    LiveGateDesignReviewDecision,
    LiveGateDesignRevocation,
    LiveGateDesignSupersession,
    StoredLiveGateDesign,
)
from backend.portfolio.kis_virtual_live_gate_design_repository import (
    VirtualLiveGateDesignRepository,
)


async def submit_live_gate_design_review(
    repository: VirtualLiveGateDesignRepository,
    *,
    design_id: str,
    operator_name: str,
    decision: LiveGateDesignReviewDecision | str,
    reason: str,
    now: datetime,
) -> LiveGateDesignReview:
    return await repository.record_review(
        design_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )


async def revoke_live_gate_design(
    repository: VirtualLiveGateDesignRepository,
    *,
    design_id: str,
    operator_name: str,
    reason: str,
    now: datetime,
) -> LiveGateDesignRevocation:
    return await repository.record_revocation(
        design_id,
        operator_name=operator_name,
        reason=reason,
        now=now,
    )


async def supersede_live_gate_design(
    repository: VirtualLiveGateDesignRepository,
    *,
    old_design_id: str,
    new_design_id: str,
    operator_name: str,
    reason: str,
    now: datetime,
) -> LiveGateDesignSupersession:
    return await repository.record_supersession(
        old_design_id,
        new_design_id,
        operator_name=operator_name,
        reason=reason,
        now=now,
    )


def summarize_live_gate_design(stored: StoredLiveGateDesign) -> dict[str, Any]:
    return {
        "design_id": stored.evidence.design_id,
        "source_status": stored.evidence.status.value,
        "design_status": stored.design_status.value,
        "operator_package_id": stored.evidence.operator_package_id,
        "readiness_id": stored.evidence.readiness_id,
        "approved_count": sum(
            item.decision is LiveGateDesignReviewDecision.APPROVED
            for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is LiveGateDesignReviewDecision.REJECTED
            for item in stored.reviews
        ),
        "revoked": bool(stored.revocations),
        "superseded": stored.superseded_by is not None,
        "design_only": True,
        "virtual_execution_allowed": False,
        "order_submission_allowed": False,
        "hashkey_allowed": False,
        "signing_allowed": False,
        "cash_order_allowed": False,
        "oms_submit_allowed": False,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
