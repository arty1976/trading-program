"""P9T convenience review helpers over the persisted ACTIVATE_SHADOW apply.

Audit only: these helpers read, replay, and derive. They never call the P8U machine,
never append the P8U or SHAA journals, and never mutate a source row.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationAction,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_contracts import (
    assert_shadow_activation_transition_closed,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceReceipt,
    ShadowActivationTransitionReview,
    ShadowActivationTransitionReviewDecision,
    StoredShadowActivationTransitionApply,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_review_rules import (
    ShadowActivationTransitionReviewPolicy,
)


async def record_shadow_activation_transition_apply(
    session: AsyncSession,
    evidence: ShadowActivationTransitionApplyEvidence,
    *,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    authorization_lineage: list[ShadowActivationAuthorizationAction],
    source_gate: CandidateRankingRolloutGateEvidence | None,
    now: datetime,
) -> ShadowActivationTransitionPersistenceReceipt:
    return await ShadowActivationTransitionRepository(
        session
    ).record_shadow_activation_transition_apply(
        evidence,
        transition_lineage=transition_lineage,
        authorization_lineage=authorization_lineage,
        source_gate=source_gate,
        now=now,
    )


async def get_shadow_activation_transition_apply(
    session: AsyncSession,
    apply_id: str,
    *,
    now: datetime,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
    | None = None,
    policy: ShadowActivationTransitionReviewPolicy | None = None,
) -> StoredShadowActivationTransitionApply | None:
    return await ShadowActivationTransitionRepository(
        session
    ).get_shadow_activation_transition_apply(
        apply_id,
        now=now,
        live_activation_lineage=live_activation_lineage,
        policy=policy,
    )


async def record_shadow_activation_transition_review(
    session: AsyncSession,
    apply_id: str,
    *,
    reviewer_principal_id: str,
    decision: ShadowActivationTransitionReviewDecision | str,
    reason: str,
    now: datetime,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
    | None = None,
) -> ShadowActivationTransitionReview:
    return await ShadowActivationTransitionRepository(
        session
    ).record_shadow_activation_transition_review(
        apply_id,
        reviewer_principal_id=reviewer_principal_id,
        decision=decision,
        reason=reason,
        now=now,
        live_activation_lineage=live_activation_lineage,
    )


async def assert_stored_shadow_activation_transition_closed(
    session: AsyncSession,
    apply_id: str,
    *,
    now: datetime,
    live_activation_lineage: list[RankingRolloutActivationTransitionEvidence]
    | None = None,
) -> StoredShadowActivationTransitionApply:
    """Downstream guard: a currently CLOSED historical apply, replayed from scratch."""
    stored = await get_shadow_activation_transition_apply(
        session,
        apply_id,
        now=now,
        live_activation_lineage=live_activation_lineage,
    )
    if stored is None:
        raise LookupError("P9T_APPLY_NOT_FOUND")
    assert_shadow_activation_transition_closed(stored)
    return stored
