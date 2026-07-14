"""P9Q fixtures: P9O/P9P clean consumption plus live DRY_RUN_ARMED P8U head."""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessReviewDecision,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    append_new_rollout_start_authorization_action,
    read_new_rollout_start_authorization_journal,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    build_new_rollout_start_authorization_action,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_contracts import (
    build_shadow_activation_readiness_evidence,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)
from backend.tests.p9o_fixtures import (
    P9O_NOW,
    applied_arm_dry_run_context,
    blocked_arm_dry_run_context,
    record_arm_dry_run_apply,
    withdraw_authorization_after_apply,
)
from backend.tests.p9p_fixtures import (
    NewRolloutStartAuthorizationPersistenceContext,
    P9P_AFTER_TTL,
    P9P_NOW,
    consumed_context_p9p,
    record_authorization_p9p,
)


P9Q_NOW = datetime(2026, 7, 9, 3, 0, tzinfo=P9O_NOW.tzinfo)
P9Q_AFTER_TTL = P9P_AFTER_TTL + timedelta(hours=1)


class ShadowActivationReadinessContext:
    def __init__(self, *, item, stored_arm, stored_authorization, live_lineage) -> None:
        self.item = item
        self.stored_arm = stored_arm
        self.stored_authorization = stored_authorization
        self.live_lineage = live_lineage

    @property
    def apply_id(self) -> str:
        return self.stored_arm.evidence.apply_id

    @property
    def authorization_id(self) -> str:
        return self.stored_authorization.evidence.authorization_id

    @property
    def activation_journal(self):
        return self.item.start_ctx.activation_journal

    @property
    def source_gate(self):
        return self.stored_arm.source_gate


async def clean_context_p9q(session, tmp_path, *, now: datetime = P9Q_NOW):
    item = await consumed_context_p9p(session, tmp_path)
    await record_authorization_p9p(session, item, now=now)
    stored_arm = await ArmDryRunTransitionRepository(session).get_apply(
        item.consumed_apply.evidence.apply_id, now=now
    )
    stored_auth = await NewRolloutStartAuthorizationRepository(
        session
    ).get_authorization(item.evidence.authorization_id, now=now)
    return ShadowActivationReadinessContext(
        item=item,
        stored_arm=stored_arm,
        stored_authorization=stored_auth,
        live_lineage=read_ranking_activation_journal(item.activation_journal),
    )


async def post_apply_withdraw_context_p9q(session, tmp_path):
    item = await consumed_context_p9p(session, tmp_path, withdraw_after_apply=True)
    await record_authorization_p9p(session, item, now=P9Q_NOW)
    stored_arm = await ArmDryRunTransitionRepository(session).get_apply(
        item.consumed_apply.evidence.apply_id, now=P9Q_NOW
    )
    stored_auth = await NewRolloutStartAuthorizationRepository(
        session
    ).get_authorization(item.evidence.authorization_id, now=P9Q_NOW)
    return ShadowActivationReadinessContext(
        item=item,
        stored_arm=stored_arm,
        stored_authorization=stored_auth,
        live_lineage=read_ranking_activation_journal(item.activation_journal),
    )


async def blocked_p9o_context_p9q(session, tmp_path):
    arm_ctx = await blocked_arm_dry_run_context(session, tmp_path)
    await record_arm_dry_run_apply(session, arm_ctx)
    stored_arm = await ArmDryRunTransitionRepository(session).get_apply(
        arm_ctx.apply_id, now=P9Q_NOW
    )
    item = NewRolloutStartAuthorizationPersistenceContext(
        start_ctx=arm_ctx.item.start_ctx,
        evidence=arm_ctx.item.authorization,
        actions=read_new_rollout_start_authorization_journal(
            arm_ctx.item.authorization_journal
        ),
        activation_lineage=read_ranking_activation_journal(arm_ctx.item.activation_journal),
        consumed_apply=stored_arm,
    )
    await record_authorization_p9p(session, item, now=P9Q_NOW)
    stored_auth = await NewRolloutStartAuthorizationRepository(
        session
    ).get_authorization(item.evidence.authorization_id, now=P9Q_NOW)
    return ShadowActivationReadinessContext(
        item=item,
        stored_arm=stored_arm,
        stored_authorization=stored_auth,
        live_lineage=read_ranking_activation_journal(item.activation_journal),
    )


async def later_p9l_dispute_context_p9q(session, tmp_path):
    ctx = await clean_context_p9q(session, tmp_path)
    await NewRolloutReadinessRepository(session).record_review(
        ctx.stored_arm.evidence.readiness_id,
        operator_name="carol",
        decision=NewRolloutReadinessReviewDecision.DISPUTE,
        reason="pause shadow readiness",
        now=P9Q_NOW,
        live_activation_lineage=ctx.stored_arm.transition_lineage[:-1],
    )
    stored_arm = await ArmDryRunTransitionRepository(session).get_apply(
        ctx.apply_id, now=P9Q_NOW
    )
    stored_auth = await NewRolloutStartAuthorizationRepository(
        session
    ).get_authorization(ctx.authorization_id, now=P9Q_NOW)
    return ShadowActivationReadinessContext(
        item=ctx.item,
        stored_arm=stored_arm,
        stored_authorization=stored_auth,
        live_lineage=ctx.live_lineage,
    )


async def record_shadow_readiness_p9q(session, ctx, *, now: datetime = P9Q_NOW):
    evidence, lineage = build_shadow_activation_readiness_evidence(
        ctx.stored_arm,
        ctx.stored_authorization,
        ctx.live_lineage,
        evaluated_at=now,
        generated_at=now,
    )
    receipt = await ShadowActivationReadinessRepository(
        session
    ).record_shadow_activation_readiness(evidence, lineage=lineage, now=now)
    await session.flush()
    return receipt, evidence, lineage


def revoke_before_apply(ctx, *, operator_name: str = "eve"):
    evidence = build_new_rollout_start_authorization_action(
        ctx.item.start_ctx.stored,
        NewRolloutStartAuthorizationAction.WITHDRAW,
        operator_name=operator_name,
        reason="reviewed",
        now=ctx.stored_arm.evidence.evaluated_at - timedelta(minutes=1),
        journal_state=replay_new_rollout_start_authorization_journal(
            ctx.item.authorization_journal
        ),
        live_activation_lineage=ctx.item.activation_lineage,
    )
    append_new_rollout_start_authorization_action(ctx.item.authorization_journal, evidence)
    return evidence


__all__ = [
    "P9Q_NOW",
    "P9Q_AFTER_TTL",
    "ShadowActivationReadinessContext",
    "clean_context_p9q",
    "post_apply_withdraw_context_p9q",
    "blocked_p9o_context_p9q",
    "later_p9l_dispute_context_p9q",
    "record_shadow_readiness_p9q",
    "revoke_before_apply",
]
