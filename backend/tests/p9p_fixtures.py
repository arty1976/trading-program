"""P9P fixtures: P9M NSAE evidence, NSAA journal, P8U RESET lineage, P9O apply."""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    read_new_rollout_start_authorization_journal,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.tests.p9m_fixtures import (
    P9M_AFTER_TTL,
    P9M_NOW,
    authorization_context,
    authorize_start,
    blocked_authorization_context,
    record_action,
)
from backend.tests.p9n_fixtures import P9N_NOW
from backend.tests.p9o_fixtures import (
    P9O_NOW,
    applied_arm_dry_run_context,
    record_arm_dry_run_apply,
    withdraw_authorization_after_apply,
)


P9P_NOW = datetime(2026, 7, 9, 2, 0, tzinfo=P9M_NOW.tzinfo)
P9P_AFTER_TTL = P9M_AFTER_TTL + timedelta(hours=1)


class NewRolloutStartAuthorizationPersistenceContext:
    def __init__(
        self,
        *,
        start_ctx,
        evidence: NewRolloutStartAuthorizationEvidence,
        actions,
        activation_lineage,
        consumed_apply=None,
    ) -> None:
        self.start_ctx = start_ctx
        self.evidence = evidence
        self.actions = actions
        self.activation_lineage = activation_lineage
        self.consumed_apply = consumed_apply

    @property
    def authorization_id(self) -> str:
        return self.evidence.authorization_id

    @property
    def authorization_journal(self):
        return self.start_ctx.journal_path

    @property
    def activation_journal(self):
        return self.start_ctx.activation_journal


def _snapshot(start_ctx, evidence, *, activation_lineage=None, consumed_apply=None):
    return NewRolloutStartAuthorizationPersistenceContext(
        start_ctx=start_ctx,
        evidence=evidence,
        actions=read_new_rollout_start_authorization_journal(start_ctx.journal_path),
        activation_lineage=(
            activation_lineage
            if activation_lineage is not None
            else read_ranking_activation_journal(start_ctx.activation_journal)
        ),
        consumed_apply=consumed_apply,
    )


def _evaluate(start_ctx, *, now: datetime = P9N_NOW):
    return evaluate_new_rollout_start_authorization(
        start_ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(
            start_ctx.journal_path
        ),
        activation_lineage=start_ctx.live_activation_lineage(),
        now=now,
    )


async def authorized_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    authorize_start(start_ctx)
    return _snapshot(start_ctx, _evaluate(start_ctx))


async def pending_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    return _snapshot(start_ctx, _evaluate(start_ctx, now=P9M_NOW))


async def partial_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    record_action(start_ctx, "APPROVE", operator_name="alice", now=P9M_NOW)
    return _snapshot(start_ctx, _evaluate(start_ctx, now=P9M_NOW + timedelta(minutes=5)))


async def blocked_context_p9p(session, tmp_path):
    start_ctx = await blocked_authorization_context(session, session, tmp_path)
    return _snapshot(start_ctx, _evaluate(start_ctx, now=P9M_NOW))


async def expired_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    authorize_start(start_ctx)
    return _snapshot(start_ctx, _evaluate(start_ctx, now=P9M_AFTER_TTL))


async def rejected_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    record_action(start_ctx, "REJECT", operator_name="alice", now=P9M_NOW)
    return _snapshot(start_ctx, _evaluate(start_ctx, now=P9M_NOW + timedelta(minutes=5)))


async def withdrawn_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    record_action(start_ctx, "WITHDRAW", operator_name="alice", now=P9M_NOW)
    return _snapshot(start_ctx, _evaluate(start_ctx, now=P9M_NOW + timedelta(minutes=5)))


async def withdrawn_after_evidence_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    authorize_start(start_ctx)
    evidence = _evaluate(start_ctx)
    record_action(
        start_ctx,
        "WITHDRAW",
        operator_name="carol",
        now=P9N_NOW + timedelta(minutes=10),
    )
    return _snapshot(start_ctx, evidence)


async def rejected_after_evidence_context_p9p(session, tmp_path):
    start_ctx = await authorization_context(session, session, tmp_path)
    record_action(start_ctx, "APPROVE", operator_name="alice", now=P9M_NOW)
    evidence = _evaluate(start_ctx, now=P9M_NOW + timedelta(minutes=5))
    record_action(
        start_ctx,
        "REJECT",
        operator_name="dana",
        reason="hold",
        now=P9M_NOW + timedelta(minutes=10),
    )
    return _snapshot(start_ctx, evidence)


async def consumed_context_p9p(session, tmp_path, *, withdraw_after_apply: bool = False):
    consumed = await applied_arm_dry_run_context(session, tmp_path)
    if withdraw_after_apply:
        withdraw_authorization_after_apply(consumed)
    await record_arm_dry_run_apply(session, consumed)
    stored_apply = await ArmDryRunTransitionRepository(session).get_apply(
        consumed.apply_id, now=P9O_NOW
    )
    assert stored_apply is not None
    activation_time_lineage = consumed.transition_lineage[:-1]
    return _snapshot(
        consumed.item.start_ctx,
        consumed.item.authorization,
        activation_lineage=activation_time_lineage,
        consumed_apply=stored_apply,
    )


async def record_authorization_p9p(session, item, *, now: datetime = P9P_NOW):
    stored_readiness = await NewRolloutReadinessRepository(session).get_readiness(
        item.evidence.readiness_id, now=item.evidence.evaluated_at
    )
    consumed_applies = await ArmDryRunTransitionRepository(
        session
    ).list_applies_for_authorization(item.evidence.authorization_id, now=now)
    receipt = await NewRolloutStartAuthorizationRepository(session).record_authorization(
        item.evidence,
        actions=item.actions,
        activation_lineage=item.activation_lineage,
        stored_readiness=stored_readiness,
        consumed_applies=consumed_applies,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9P_NOW",
    "P9P_AFTER_TTL",
    "NewRolloutStartAuthorizationPersistenceContext",
    "authorized_context_p9p",
    "pending_context_p9p",
    "partial_context_p9p",
    "blocked_context_p9p",
    "expired_context_p9p",
    "rejected_context_p9p",
    "withdrawn_context_p9p",
    "withdrawn_after_evidence_context_p9p",
    "rejected_after_evidence_context_p9p",
    "consumed_context_p9p",
    "record_authorization_p9p",
]
