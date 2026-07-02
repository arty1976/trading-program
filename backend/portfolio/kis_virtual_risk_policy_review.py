"""P8D operator review, revocation, supersession, and status services."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyReview,
    RiskPolicyReviewDecision,
    RiskPolicyRevocation,
    RiskPolicySupersession,
    StoredRiskPolicy,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
)


async def submit_risk_policy_review(
    repository: VirtualRiskPolicyRepository,
    *,
    policy_id: str,
    operator_name: str,
    decision: RiskPolicyReviewDecision | str,
    reason: str,
    now: datetime,
) -> RiskPolicyReview:
    return await repository.record_review(
        policy_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )


async def revoke_risk_policy(
    repository: VirtualRiskPolicyRepository,
    *,
    policy_id: str,
    operator_name: str,
    reason: str,
    now: datetime,
) -> RiskPolicyRevocation:
    return await repository.record_revocation(
        policy_id,
        operator_name=operator_name,
        reason=reason,
        now=now,
    )


async def supersede_risk_policy(
    repository: VirtualRiskPolicyRepository,
    *,
    old_policy_id: str,
    new_policy_id: str,
    operator_name: str,
    reason: str,
    now: datetime,
) -> RiskPolicySupersession:
    return await repository.record_supersession(
        old_policy_id,
        new_policy_id,
        operator_name=operator_name,
        reason=reason,
        now=now,
    )


def summarize_risk_policy(stored: StoredRiskPolicy) -> dict[str, Any]:
    policy = stored.evidence.policy
    return {
        "policy_id": stored.evidence.risk_policy_id,
        "policy_version": policy.policy_version,
        "source_status": stored.evidence.status.value,
        "policy_status": stored.policy_status.value,
        "design_id": stored.evidence.design_id,
        "design_status": stored.evidence.design_status.value,
        "effective_from": (
            policy.effective_from.isoformat() if policy.effective_from else None
        ),
        "effective_until": (
            policy.effective_until.isoformat() if policy.effective_until else None
        ),
        "approved_count": sum(
            item.decision is RiskPolicyReviewDecision.APPROVED
            for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is RiskPolicyReviewDecision.REJECTED
            for item in stored.reviews
        ),
        "revoked": bool(stored.revocations),
        "superseded": stored.superseded_by is not None,
        "policy_only": True,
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
