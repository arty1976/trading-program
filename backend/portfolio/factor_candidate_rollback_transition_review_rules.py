"""P9B review-policy judgment for persisted P9A apply evidence.

Status mapping from the P9A apply status plus post-apply operator reviews:

* ``APPLY_BLOCKED``                      -> ``APPLY_BLOCKED`` (reviews do not change it)
* applied, no reviews                    -> ``APPLIED_UNREVIEWED``
* applied + any DISPUTE                  -> ``APPLIED_DISPUTED``
* applied + any CONFIRM (no DISPUTE)     -> ``CONFIRM_ROLLBACK_CANDIDATE``
* applied + any ACK                      -> ``APPLIED_ACKNOWLEDGED``

DISPUTE outranks CONFIRM. This is the mirror of P8Y's ESCALATE-over-DISMISS rule,
not a contradiction of it: in both phases the decision that *halts* progress wins.
There, escalating a breach was the cautious call; here, disputing an applied
rollback request is. A CONFIRM_ROLLBACK candidate proposes advancing the P8U
machine to ROLLED_BACK, so a single dissenting operator must be able to stop it.

Reaching ``CONFIRM_ROLLBACK_CANDIDATE`` is an analysis outcome only: it never
applies the P8U transition, never executes a system rollback, and never replaces
the production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyEvidence,
    RollbackTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    ConfirmRollbackReviewCandidate,
    RollbackTransitionPersistenceStatus,
    RollbackTransitionReview,
    RollbackTransitionReviewDecision,
    confirm_rollback_candidate_fingerprint,
)


class RollbackTransitionReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # A single dissenting operator halts the CONFIRM_ROLLBACK proposal.
    dispute_overrides_confirm: bool = True


def default_rollback_transition_review_policy() -> RollbackTransitionReviewPolicy:
    return RollbackTransitionReviewPolicy()


def is_confirm_candidate_eligible(
    evidence: RollbackTransitionApplyEvidence,
    reviews: list[RollbackTransitionReview],
    *,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> bool:
    """Whether a CONFIRM on this apply can bind a P8U CONFIRM_ROLLBACK proposal."""
    if policy is None:
        policy = default_rollback_transition_review_policy()
    if evidence.status is not RollbackTransitionApplyStatus.ROLLBACK_REQUESTED_APPLIED:
        return False
    if not evidence.transition_applied or evidence.applied_transition_id is None:
        return False
    if policy.dispute_overrides_confirm and any(
        r.decision is RollbackTransitionReviewDecision.DISPUTE for r in reviews
    ):
        return False
    return True


def evaluate_rollback_transition_status(
    evidence: RollbackTransitionApplyEvidence,
    reviews: list[RollbackTransitionReview],
    *,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> RollbackTransitionPersistenceStatus:
    if policy is None:
        policy = default_rollback_transition_review_policy()

    if evidence.status is not RollbackTransitionApplyStatus.ROLLBACK_REQUESTED_APPLIED:
        return RollbackTransitionPersistenceStatus.APPLY_BLOCKED

    has_confirm = any(
        r.decision is RollbackTransitionReviewDecision.CONFIRM for r in reviews
    )
    has_dispute = any(
        r.decision is RollbackTransitionReviewDecision.DISPUTE for r in reviews
    )
    has_ack = any(r.decision is RollbackTransitionReviewDecision.ACK for r in reviews)

    if has_dispute and (not has_confirm or policy.dispute_overrides_confirm):
        return RollbackTransitionPersistenceStatus.APPLIED_DISPUTED

    if has_confirm:
        return RollbackTransitionPersistenceStatus.CONFIRM_ROLLBACK_CANDIDATE

    if has_ack:
        return RollbackTransitionPersistenceStatus.APPLIED_ACKNOWLEDGED

    return RollbackTransitionPersistenceStatus.APPLIED_UNREVIEWED


def build_confirm_rollback_candidate(
    evidence: RollbackTransitionApplyEvidence,
    review: RollbackTransitionReview,
    *,
    now: datetime,
    reviews: list[RollbackTransitionReview] | None = None,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> ConfirmRollbackReviewCandidate | None:
    """Build the P8U ``CONFIRM_ROLLBACK`` proposal a CONFIRM review raises.

    Returns ``None`` when the apply never advanced the journal or a DISPUTE has
    already been recorded. The candidate is a proposal only: P9B never applies the
    transition and never executes a system rollback.
    """
    if policy is None:
        policy = default_rollback_transition_review_policy()
    if review.decision is not RollbackTransitionReviewDecision.CONFIRM:
        return None
    if not is_confirm_candidate_eligible(evidence, reviews or [], policy=policy):
        return None

    draft = ConfirmRollbackReviewCandidate.model_construct(
        confirm_candidate_id="CRCC-" + "0" * 24,
        apply_id=evidence.apply_id,
        authorization_id=evidence.authorization_id,
        monitoring_candidate_id=evidence.candidate_id,
        summary_id=evidence.summary_id,
        source_transition_id=evidence.applied_transition_id,
        adoption_id=evidence.adoption_id,
        source_gate_id=evidence.source_gate_id,
        confirm_review_id=review.review_id,
        operator_name=review.operator_name,
        reason_codes=sorted(
            {
                "P9B_CONFIRM_ROLLBACK_CANDIDATE",
                "P9B_OPERATOR_MUST_APPLY_P8U_TRANSITION_SEPARATELY",
            }
        ),
        generated_at=now,
        output_fingerprint="0" * 64,
    )
    fingerprint = confirm_rollback_candidate_fingerprint(draft)
    data = draft.model_dump(mode="python")
    data["confirm_candidate_id"] = "CRCC-" + fingerprint[:24]
    data["output_fingerprint"] = fingerprint
    return ConfirmRollbackReviewCandidate.model_validate(data)
