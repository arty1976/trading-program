"""P9E fixtures: a real P9D apply plus both of its lineages.

The whole chain upstream is genuine: P8U driven to ROLLED_BACK by a real P9D
apply, whose P8U ``CRAT`` transition chain and P9C ``CFAA`` authorization chain are
read straight off the journals P9D used.

Note the two databases: the upstream P9B repository lives in ``p9b_database`` and
P9E persists into ``p9e_database``. In production both are the same database; the
fixtures keep them apart only because ``Base.metadata.create_all`` builds one
schema per fixture.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    read_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_transition_applier import (
    apply_confirm_rollback_transition,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.tests.p9d_fixtures import P9D_NOW, authorized_confirm_context, dispute_the_apply


P9E_NOW = datetime(2026, 7, 8, 16, 0, tzinfo=P9D_NOW.tzinfo)


class ClosedContext:
    def __init__(self, *, ctx, evidence, transition, transition_lineage, authorization_lineage):
        self.ctx = ctx
        self.evidence = evidence
        self.transition = transition
        self.transition_lineage = transition_lineage
        self.authorization_lineage = authorization_lineage

    @property
    def apply_id(self) -> str:
        return self.evidence.apply_id


def _lineage_up_to(journal: Path, transition_id: str | None):
    chain = read_ranking_activation_journal(journal)
    if transition_id is None:
        return chain
    index = next(i for i, t in enumerate(chain) if t.transition_id == transition_id)
    return chain[: index + 1]


async def _build(upstream_session, tmp_path, *, operator: str, blocked: bool = False):
    ctx = await authorized_confirm_context(upstream_session, tmp_path)
    if blocked:
        # A P9B DISPUTE after the P9C approvals makes the apply refuse.
        await dispute_the_apply(upstream_session, ctx, operator="bob")
    result = await apply_confirm_rollback_transition(
        upstream_session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name=operator,
        reason="confirm the rollback",
        now=P9D_NOW,
    )
    evidence = result.evidence
    transition_lineage = _lineage_up_to(
        ctx.activation_journal, evidence.applied_transition_id
    )
    authorization_lineage = read_confirm_authorization_journal(ctx.authorization_journal)
    return ClosedContext(
        ctx=ctx,
        evidence=evidence,
        transition=result.transition,
        transition_lineage=transition_lineage,
        authorization_lineage=authorization_lineage,
    )


async def closed_context(upstream_session, tmp_path, *, operator: str = "alice"):
    """A real P9D apply that advanced the P8U journal to ROLLED_BACK."""
    closed = await _build(upstream_session, tmp_path, operator=operator)
    assert closed.evidence.transition_applied is True
    return closed


async def blocked_context(upstream_session, tmp_path, *, operator: str = "mallory"):
    """A real P9D apply refused because the applier is not an approver."""
    closed = await _build(upstream_session, tmp_path, operator=operator)
    assert closed.evidence.transition_applied is False
    return closed


async def disputed_upstream_context(upstream_session, tmp_path, *, operator: str = "alice"):
    """A real P9D apply refused because P9B recorded a DISPUTE."""
    closed = await _build(upstream_session, tmp_path, operator=operator, blocked=True)
    assert closed.evidence.confirm_candidate_still_valid is False
    return closed


async def record_apply(session, closed: ClosedContext, *, now: datetime = P9E_NOW):
    repository = ConfirmTransitionRepository(session)
    receipt = await repository.record_apply(
        closed.evidence,
        transition_lineage=closed.transition_lineage,
        authorization_lineage=closed.authorization_lineage,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9E_NOW",
    "ClosedContext",
    "closed_context",
    "blocked_context",
    "disputed_upstream_context",
    "record_apply",
]
