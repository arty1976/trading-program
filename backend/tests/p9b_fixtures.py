"""P9B fixtures: real P9A apply/preflight evidence plus persistence helpers.

Everything upstream is genuine: a real P8U journal driven to SHADOW_ACTIVE, a P8Y
candidate bound to its head, a P8Z two-operator authorization, and a real P9A
apply. The resulting ``RTAE`` evidence and its ``CRAT`` lineage are therefore
fingerprint- and chain-consistent with what production would persist.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_transition_applier import (
    apply_request_rollback_transition,
    preflight_rollback_transition_apply,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    RollbackTransitionApplyMode,
    build_rollback_transition_preflight_evidence,
)
from backend.portfolio.factor_candidate_rollback_transition_repository import (
    RollbackTransitionRepository,
)
from backend.tests.p9a_fixtures import P9A_NOW, authorized_context


P9B_NOW = datetime(2026, 7, 8, 13, 0, tzinfo=P9A_NOW.tzinfo)


class AppliedContext:
    def __init__(self, *, ctx, evidence, transition, lineage):
        self.ctx = ctx
        self.evidence = evidence
        self.transition = transition
        self.lineage = lineage

    @property
    def apply_id(self) -> str:
        return self.evidence.apply_id


def _lineage_up_to(journal: Path, transition_id: str | None):
    chain = read_ranking_activation_journal(journal)
    if transition_id is None:
        return chain
    index = next(i for i, t in enumerate(chain) if t.transition_id == transition_id)
    return chain[: index + 1]


def applied_context(tmp_path, *, operator: str = "alice") -> AppliedContext:
    """A real P9A apply that advanced the P8U journal to ROLLBACK_REQUESTED."""
    ctx = authorized_context(tmp_path)
    result = apply_request_rollback_transition(
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name=operator,
        reason="authorized rollback request",
        now=P9A_NOW,
    )
    lineage = _lineage_up_to(
        ctx.activation_journal, result.evidence.applied_transition_id
    )
    return AppliedContext(
        ctx=ctx,
        evidence=result.evidence,
        transition=result.transition,
        lineage=lineage,
    )


def blocked_context(tmp_path, *, operator: str = "mallory") -> AppliedContext:
    """A real P9A apply refused because the applier is not an approver."""
    ctx = authorized_context(tmp_path)
    result = apply_request_rollback_transition(
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name=operator,
        reason="not an approver",
        now=P9A_NOW,
    )
    assert result.transition is None
    lineage = read_ranking_activation_journal(ctx.activation_journal)
    return AppliedContext(ctx=ctx, evidence=result.evidence, transition=None, lineage=lineage)


def preflight_evidence(tmp_path, *, operator: str = "alice"):
    """A P9B-native RTPE record built from a real P9A preflight."""
    ctx = authorized_context(tmp_path)
    preflight = preflight_rollback_transition_apply(
        ctx.authorization,
        activation_transitions=read_ranking_activation_journal(ctx.activation_journal),
        authorization_state=replay_rollback_authorization_journal(
            ctx.authorization_journal
        ),
        applier_operator_name=operator,
        now=P9A_NOW,
    )
    return build_rollback_transition_preflight_evidence(
        ctx.authorization, preflight, applier_operator_name=operator, now=P9A_NOW
    )


async def record_apply(session, applied: AppliedContext, *, now: datetime = P9B_NOW,
                       apply_mode=RollbackTransitionApplyMode.APPLY):
    repository = RollbackTransitionRepository(session)
    receipt = await repository.record_apply(
        applied.evidence, lineage=applied.lineage, apply_mode=apply_mode, now=now
    )
    await session.flush()
    return receipt


__all__ = [
    "P9B_NOW",
    "AppliedContext",
    "applied_context",
    "blocked_context",
    "preflight_evidence",
    "record_apply",
]
