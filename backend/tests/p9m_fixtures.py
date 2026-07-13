"""P9M fixtures: a persisted P9L ready candidate plus NSAA journal helpers."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessReviewDecision,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    NewRolloutStartAuthorizationPolicy,
    build_new_rollout_start_authorization_action,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    append_new_rollout_start_authorization_action,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.tests.p9l_fixtures import (
    P9L_NOW,
    blocked_readiness_context,
    readiness_context,
    record_readiness,
    withdraw_authorization_after_evidence,
)


P9M_NOW = datetime(2026, 7, 8, 22, 0, tzinfo=P9L_NOW.tzinfo)
P9M_AFTER_TTL = P9M_NOW + timedelta(hours=25)


class NewRolloutStartAuthorizationContext:
    def __init__(self, *, readiness_ctx, stored, journal_path: Path):
        self.readiness_ctx = readiness_ctx
        self.stored = stored
        self.journal_path = journal_path

    @property
    def readiness(self):
        return self.stored.evidence

    @property
    def readiness_id(self) -> str:
        return self.readiness.readiness_id

    @property
    def activation_journal(self) -> Path:
        return self.readiness_ctx.activation_journal

    def live_activation_lineage(self):
        return read_ranking_activation_journal(self.activation_journal)


async def authorization_context(
    upstream_session, readiness_session, tmp_path
) -> NewRolloutStartAuthorizationContext:
    """A clean P9L ready candidate whose live P8U head is RESET/DISABLED/NONE."""
    readiness_ctx = await readiness_context(upstream_session, tmp_path)
    _, evidence = await record_readiness(readiness_session, readiness_ctx)
    await readiness_session.commit()
    stored = await NewRolloutReadinessRepository(readiness_session).get_readiness(
        evidence.readiness_id,
        now=P9M_NOW,
        live_activation_lineage=readiness_ctx.live_activation_lineage(),
    )
    return NewRolloutStartAuthorizationContext(
        readiness_ctx=readiness_ctx,
        stored=stored,
        journal_path=tmp_path / "new-rollout-start-authorization.jsonl",
    )


async def blocked_authorization_context(
    upstream_session, readiness_session, tmp_path
) -> NewRolloutStartAuthorizationContext:
    readiness_ctx = await blocked_readiness_context(upstream_session, tmp_path)
    _, evidence = await record_readiness(readiness_session, readiness_ctx)
    await readiness_session.commit()
    stored = await NewRolloutReadinessRepository(readiness_session).get_readiness(
        evidence.readiness_id,
        now=P9M_NOW,
        live_activation_lineage=readiness_ctx.live_activation_lineage(),
    )
    return NewRolloutStartAuthorizationContext(
        readiness_ctx=readiness_ctx,
        stored=stored,
        journal_path=tmp_path / "new-rollout-start-authorization.jsonl",
    )


async def revoked_authorization_context(
    upstream_session, readiness_session, tmp_path
) -> NewRolloutStartAuthorizationContext:
    readiness_ctx = await readiness_context(upstream_session, tmp_path)
    withdraw_authorization_after_evidence(readiness_ctx)
    _, evidence = await record_readiness(readiness_session, readiness_ctx)
    await readiness_session.commit()
    stored = await NewRolloutReadinessRepository(readiness_session).get_readiness(
        evidence.readiness_id,
        now=P9M_NOW,
        live_activation_lineage=readiness_ctx.live_activation_lineage(),
    )
    return NewRolloutStartAuthorizationContext(
        readiness_ctx=readiness_ctx,
        stored=stored,
        journal_path=tmp_path / "new-rollout-start-authorization.jsonl",
    )


async def disputed_authorization_context(
    upstream_session, readiness_session, tmp_path
) -> NewRolloutStartAuthorizationContext:
    ctx = await authorization_context(upstream_session, readiness_session, tmp_path)
    await NewRolloutReadinessRepository(readiness_session).record_review(
        ctx.readiness_id,
        operator_name="carol",
        decision=NewRolloutReadinessReviewDecision.DISPUTE,
        reason="hold the next rollout",
        now=P9M_NOW,
        live_activation_lineage=ctx.live_activation_lineage(),
    )
    await readiness_session.commit()
    stored = await NewRolloutReadinessRepository(readiness_session).get_readiness(
        ctx.readiness_id,
        now=P9M_NOW,
        live_activation_lineage=ctx.live_activation_lineage(),
    )
    return NewRolloutStartAuthorizationContext(
        readiness_ctx=ctx.readiness_ctx,
        stored=stored,
        journal_path=ctx.journal_path,
    )


def record_action(
    ctx: NewRolloutStartAuthorizationContext,
    action: NewRolloutStartAuthorizationAction | str,
    *,
    operator_name: str,
    reason: str = "reviewed",
    now: datetime = P9M_NOW,
    policy: NewRolloutStartAuthorizationPolicy | None = None,
):
    state = replay_new_rollout_start_authorization_journal(ctx.journal_path)
    evidence = build_new_rollout_start_authorization_action(
        ctx.stored,
        NewRolloutStartAuthorizationAction(action),
        now=now,
        operator_name=operator_name,
        reason=reason,
        journal_state=state,
        policy=policy,
        live_activation_lineage=ctx.live_activation_lineage(),
    )
    append_new_rollout_start_authorization_action(ctx.journal_path, evidence)
    return evidence


def authorize_start(
    ctx: NewRolloutStartAuthorizationContext,
    *,
    now: datetime = P9M_NOW,
    policy: NewRolloutStartAuthorizationPolicy | None = None,
):
    record_action(ctx, "APPROVE", operator_name="alice", now=now, policy=policy)
    record_action(
        ctx, "APPROVE", operator_name="bob", now=now + timedelta(hours=1), policy=policy
    )
    return replay_new_rollout_start_authorization_journal(ctx.journal_path)


__all__ = [
    "P9M_NOW",
    "P9M_AFTER_TTL",
    "NewRolloutStartAuthorizationContext",
    "authorization_context",
    "blocked_authorization_context",
    "revoked_authorization_context",
    "disputed_authorization_context",
    "record_action",
    "authorize_start",
]
