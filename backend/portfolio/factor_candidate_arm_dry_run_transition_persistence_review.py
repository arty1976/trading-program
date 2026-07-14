"""P9O operator review helpers for persisted ARM_DRY_RUN transitions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionReview,
    ArmDryRunTransitionReviewDecision,
    StoredArmDryRunTransitionApply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_review_rules import (
    ArmDryRunTransitionReviewPolicy,
    evaluate_arm_dry_run_transition_status,
)


class ArmDryRunTransitionReviewError(RuntimeError):
    """Raised when a P9O review cannot be recorded or summarized."""


async def submit_arm_dry_run_transition_review(
    session: AsyncSession,
    apply_id: str,
    *,
    operator_name: str,
    decision: ArmDryRunTransitionReviewDecision | str,
    reason: str,
    now: datetime,
    policy: ArmDryRunTransitionReviewPolicy | None = None,
) -> ArmDryRunTransitionReview:
    repository = ArmDryRunTransitionRepository(session)
    try:
        return await repository.record_review(
            apply_id,
            operator_name=operator_name,
            decision=decision,
            reason=reason,
            now=now,
            policy=policy,
        )
    except Exception as exc:
        raise ArmDryRunTransitionReviewError("P9O_REVIEW_REJECTED") from exc


def summarize_arm_dry_run_transition_apply(
    stored: StoredArmDryRunTransitionApply,
    *,
    policy: ArmDryRunTransitionReviewPolicy | None = None,
) -> dict[str, Any]:
    evidence = stored.evidence
    status = evaluate_arm_dry_run_transition_status(
        evidence,
        stored.reviews,
        readiness_current_status=stored.readiness_current_status,
        authorization_revoked_after_apply=stored.authorization_revoked_after_apply,
        policy=policy,
    )
    return {
        "apply_id": evidence.apply_id,
        "authorization_id": evidence.authorization_id,
        "readiness_id": evidence.readiness_id,
        "source_status": evidence.status.value,
        "evidence_status": status.value,
        "readiness_current_status": (
            stored.readiness_current_status.value
            if stored.readiness_current_status is not None
            else None
        ),
        "authorization_action_count": stored.authorization_action_count,
        "authorization_revoked_after_apply": stored.authorization_revoked_after_apply,
        "revoking_action_id": stored.revoking_action_id,
        "revoking_action_type": stored.revoking_action_type,
        "transition_applied": evidence.transition_applied,
        "arm_dry_run_applied": evidence.arm_dry_run_applied,
        "dry_run_armed": evidence.dry_run_armed,
        "applied_transition_id": evidence.applied_transition_id,
        "observed_pre_apply_head": evidence.observed_pre_apply_head,
        "source_reset_transition_id": evidence.source_reset_transition_id,
        "source_confirm_transition_id": evidence.source_confirm_transition_id,
        "source_gate_id": evidence.source_gate_id,
        "transition_lineage_length": len(stored.transition_lineage),
        "authorization_lineage_length": len(stored.authorization_lineage),
        "review_count": len(stored.reviews),
        "has_ack": any(
            r.decision is ArmDryRunTransitionReviewDecision.ACK for r in stored.reviews
        ),
        "has_dispute": any(
            r.decision is ArmDryRunTransitionReviewDecision.DISPUTE
            for r in stored.reviews
        ),
        "rollout_started": False,
        "shadow_activated": False,
        "ranking_replacement_allowed": False,
        "order_oms_kis_broker_calls": 0,
    }
