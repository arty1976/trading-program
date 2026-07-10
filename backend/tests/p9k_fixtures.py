"""P9K fixtures: real P9H RSAE evidence, RSAA journal, and P8U lineage."""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    evaluate_reset_authorization,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    read_reset_authorization_journal,
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_reset_authorization_repository import (
    ResetAuthorizationRepository,
)
from backend.tests.p9e_fixtures import record_apply
from backend.tests.p9h_fixtures import (
    P9H_NOW,
    authorize,
    record_action,
    reset_context,
)


P9K_NOW = datetime(2026, 7, 8, 17, 30, tzinfo=P9H_NOW.tzinfo)
P9K_AFTER_TTL = P9H_NOW + timedelta(hours=25)


class ResetAuthorizationContext:
    def __init__(self, *, ctx, evidence, actions, activation_lineage):
        self.ctx = ctx
        self.evidence = evidence
        self.actions = actions
        self.activation_lineage = activation_lineage

    @property
    def authorization_id(self) -> str:
        return self.evidence.authorization_id


def _evaluate(ctx, *, now: datetime = P9H_NOW) -> ResetAuthorizationEvidence:
    return evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=replay_ranking_activation_journal(ctx.activation_journal),
        now=now,
    )


def _snapshot(ctx, evidence) -> ResetAuthorizationContext:
    return ResetAuthorizationContext(
        ctx=ctx,
        evidence=evidence,
        actions=read_reset_authorization_journal(ctx.journal_path),
        activation_lineage=read_ranking_activation_journal(ctx.activation_journal),
    )


def snapshot_current_journal(ctx, evidence) -> ResetAuthorizationContext:
    return _snapshot(ctx, evidence)


async def authorized_context_p9k(upstream_session, tmp_path) -> ResetAuthorizationContext:
    ctx = await reset_context(upstream_session, tmp_path)
    authorize(ctx)
    return _snapshot(ctx, _evaluate(ctx))


async def pending_context(upstream_session, tmp_path) -> ResetAuthorizationContext:
    ctx = await reset_context(upstream_session, tmp_path)
    return _snapshot(ctx, _evaluate(ctx))


async def partial_context(upstream_session, tmp_path) -> ResetAuthorizationContext:
    ctx = await reset_context(upstream_session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    return _snapshot(ctx, _evaluate(ctx))


async def withdrawn_after_evidence_context(
    upstream_session, tmp_path
) -> ResetAuthorizationContext:
    ctx = await reset_context(upstream_session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx)
    record_action(
        ctx,
        "WITHDRAW",
        operator_name="carol",
        now=P9H_NOW + timedelta(hours=2),
    )
    return _snapshot(ctx, evidence)


async def rejected_after_evidence_context(
    upstream_session, tmp_path
) -> ResetAuthorizationContext:
    ctx = await reset_context(upstream_session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    evidence = _evaluate(ctx)
    record_action(
        ctx,
        "REJECT",
        operator_name="dana",
        reason="not needed",
        now=P9H_NOW + timedelta(hours=1),
    )
    return _snapshot(ctx, evidence)


async def ensure_stored_close(session, item: ResetAuthorizationContext):
    await record_apply(session, item.ctx.closed)
    await session.flush()
    stored = await ConfirmTransitionRepository(session).get_apply(
        item.evidence.close_apply_id
    )
    assert stored is not None
    return stored


async def record_authorization(
    session,
    item: ResetAuthorizationContext,
    *,
    now: datetime = P9K_NOW,
):
    stored_close = await ensure_stored_close(session, item)
    repository = ResetAuthorizationRepository(session)
    receipt = await repository.record_authorization(
        item.evidence,
        actions=item.actions,
        activation_lineage=item.activation_lineage,
        stored_close=stored_close,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9K_NOW",
    "P9K_AFTER_TTL",
    "ResetAuthorizationContext",
    "authorized_context_p9k",
    "pending_context",
    "partial_context",
    "withdrawn_after_evidence_context",
    "rejected_after_evidence_context",
    "snapshot_current_journal",
    "ensure_stored_close",
    "record_authorization",
]
