"""P9E review-policy judgment for persisted P9D confirm-apply evidence.

The rollback chain terminates here, so there are only three statuses and no
further transition proposal:

* ``CONFIRM_APPLY_BLOCKED``            -> ``CLOSE_BLOCKED``  (reviews do not change it)
* applied + any DISPUTE                -> ``CLOSE_DISPUTED``
* applied, otherwise (unreviewed / ACK)-> ``ROLLBACK_CHAIN_CLOSED``

ACK records that an operator saw the close; it does not alter the outcome, because
the P8U journal already reads ROLLED_BACK. DISPUTE outranks ACK: as in P8Y and
P9B, the decision that flags a problem wins. A DISPUTE cannot un-append the P8U
transition -- the journal is append-only -- but it marks the close as contested so
no downstream consumer treats the chain as cleanly closed.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
    ConfirmTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
    ConfirmTransitionReview,
    ConfirmTransitionReviewDecision,
)


class ConfirmTransitionReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # A single dissenting operator marks the close as contested.
    dispute_overrides_ack: bool = True


def default_confirm_transition_review_policy() -> ConfirmTransitionReviewPolicy:
    return ConfirmTransitionReviewPolicy()


def evaluate_confirm_transition_status(
    evidence: ConfirmTransitionApplyEvidence,
    reviews: list[ConfirmTransitionReview],
    *,
    policy: ConfirmTransitionReviewPolicy | None = None,
) -> ConfirmTransitionPersistenceStatus:
    if policy is None:
        policy = default_confirm_transition_review_policy()

    if evidence.status is not ConfirmTransitionApplyStatus.ROLLED_BACK_APPLIED:
        return ConfirmTransitionPersistenceStatus.CLOSE_BLOCKED

    has_dispute = any(
        r.decision is ConfirmTransitionReviewDecision.DISPUTE for r in reviews
    )
    if has_dispute and policy.dispute_overrides_ack:
        return ConfirmTransitionPersistenceStatus.CLOSE_DISPUTED

    return ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED
