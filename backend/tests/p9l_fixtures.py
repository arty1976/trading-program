"""P9L fixtures: a persisted P9J/P9K/P9E cycle plus a live P8U RESET head.

Each context persists all three upstream sources into the P9L session -- the P9E
rollback-chain close (``CTAE``), the P9J RESET apply (``RSTE``), and the P9K RESET
authorization (``RSAE`` + ``RSAA`` journal) -- then records the readiness evidence
against the live P8U activation journal whose head is the applied RESET ``CRAT``
(``DISABLED`` / ``NONE``).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    build_new_rollout_readiness_evidence,
    build_new_rollout_readiness_lineage,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    read_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_repository import (
    ResetAuthorizationRepository,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)
from backend.tests.p9e_fixtures import record_apply
from backend.tests.p9h_fixtures import P9H_NOW, record_action
from backend.tests.p9j_fixtures import (
    P9J_NOW,
    applied_reset_context,
    blocked_reset_context,
)
from backend.tests.p9k_fixtures import P9K_NOW


P9L_NOW = datetime(2026, 7, 8, 21, 0, tzinfo=P9H_NOW.tzinfo)
P9L_AFTER_TTL = P9H_NOW + timedelta(hours=30)


def _lineage_up_to(journal: Path, transition_id: str):
    chain = read_ranking_activation_journal(journal)
    index = next(i for i, t in enumerate(chain) if t.transition_id == transition_id)
    return chain[: index + 1]


class NewRolloutReadinessContext:
    def __init__(self, *, reset_ctx):
        self.reset_ctx = reset_ctx

    @property
    def rste(self):
        return self.reset_ctx.evidence

    @property
    def rsae(self):
        return self.reset_ctx.item.authorization

    @property
    def p9e_closed(self):
        return self.reset_ctx.item.ctx.closed

    @property
    def activation_journal(self) -> Path:
        return self.reset_ctx.activation_journal

    @property
    def authorization_journal(self) -> Path:
        return self.reset_ctx.authorization_journal

    def live_activation_lineage(self):
        return read_ranking_activation_journal(self.activation_journal)


async def readiness_context(upstream_session, tmp_path) -> NewRolloutReadinessContext:
    """A cleanly applied RESET cycle: P8U head is the RESET CRAT (DISABLED/NONE)."""
    reset_ctx = await applied_reset_context(upstream_session, tmp_path)
    return NewRolloutReadinessContext(reset_ctx=reset_ctx)


async def blocked_readiness_context(
    upstream_session, tmp_path
) -> NewRolloutReadinessContext:
    """A blocked P9J RESET apply: RESET was never applied (P8U head still CONFIRM)."""
    reset_ctx = await blocked_reset_context(upstream_session, tmp_path)
    return NewRolloutReadinessContext(reset_ctx=reset_ctx)


def withdraw_authorization_after_evidence(
    ctx: NewRolloutReadinessContext, *, operator_name: str = "carol"
):
    """Append a post-evidence WITHDRAW to the RSAA journal (revokes P9K)."""
    record_action(
        ctx.reset_ctx.item.ctx,
        "WITHDRAW",
        operator_name=operator_name,
        now=P9H_NOW + timedelta(hours=3),
    )


async def persist_sources(session, ctx: NewRolloutReadinessContext):
    """Persist P9E, P9J and P9K into the P9L session and return the stored trio."""
    await record_apply(session, ctx.p9e_closed)
    await session.flush()
    stored_close = await ConfirmTransitionRepository(session).get_apply(
        ctx.rste.close_apply_id
    )
    assert stored_close is not None

    await ResetTransitionRepository(session).record_apply(
        ctx.rste,
        transition_lineage=ctx.reset_ctx.transition_lineage,
        authorization_lineage=ctx.reset_ctx.authorization_lineage,
        stored_close=stored_close,
        now=P9J_NOW,
    )

    rsaa_actions = read_reset_authorization_journal(ctx.authorization_journal)
    confirm_lineage = _lineage_up_to(
        ctx.activation_journal, ctx.rsae.current_activation_transition_id
    )
    await ResetAuthorizationRepository(session).record_authorization(
        ctx.rsae,
        actions=rsaa_actions,
        activation_lineage=confirm_lineage,
        stored_close=stored_close,
        now=P9K_NOW,
    )
    await session.flush()

    stored_reset = await ResetTransitionRepository(session).get_apply(ctx.rste.apply_id)
    stored_authorization = await ResetAuthorizationRepository(session).get_authorization(
        ctx.rsae.authorization_id, now=P9L_NOW
    )
    return stored_reset, stored_authorization, stored_close


async def build_readiness_evidence(
    session,
    ctx: NewRolloutReadinessContext,
    *,
    now: datetime = P9L_NOW,
    live_lineage=None,
):
    stored_reset, stored_authorization, stored_close = await persist_sources(session, ctx)
    if live_lineage is None:
        live_lineage = ctx.live_activation_lineage()
    evidence, confirm_txn, reset_txn = build_new_rollout_readiness_evidence(
        stored_reset,
        stored_authorization,
        stored_close,
        live_lineage,
        evaluated_at=now,
        generated_at=now,
    )
    lineage = build_new_rollout_readiness_lineage(evidence, confirm_txn, reset_txn)
    return evidence, lineage


async def record_readiness(
    session,
    ctx: NewRolloutReadinessContext,
    *,
    now: datetime = P9L_NOW,
    live_lineage=None,
):
    evidence, lineage = await build_readiness_evidence(
        session, ctx, now=now, live_lineage=live_lineage
    )
    receipt = await NewRolloutReadinessRepository(session).record_readiness(
        evidence, lineage=lineage, now=now
    )
    await session.flush()
    return receipt, evidence


__all__ = [
    "P9L_NOW",
    "P9L_AFTER_TTL",
    "NewRolloutReadinessContext",
    "readiness_context",
    "blocked_readiness_context",
    "withdraw_authorization_after_evidence",
    "persist_sources",
    "build_readiness_evidence",
    "record_readiness",
]
