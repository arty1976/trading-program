"""P9G fixtures: real P9C CFAE authorization evidence, journal, and P8U lineage.

The chain upstream is genuine: a real P8U journal at ROLLBACK_REQUESTED, a P9B
``CRCC`` candidate bound to its head, and a P9C two-operator authorization. The
``*_after_evidence`` builders then append a WITHDRAW / REJECT to the journal
**after** the evidence was cut -- the post-hoc revocation P9G makes auditable.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_authorization_gate import (
    evaluate_confirm_rollback_authorization,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    read_confirm_authorization_journal,
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_confirm_authorization_repository import (
    ConfirmAuthorizationRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.tests.p9c_fixtures import (
    P9C_NOW,
    confirm_candidate_context,
    record_action,
)


P9G_NOW = datetime(2026, 7, 8, 13, 0, tzinfo=P9C_NOW.tzinfo)
P9G_AFTER_TTL = P9C_NOW + timedelta(hours=25)


class AuthorizationContext:
    def __init__(self, *, ctx, evidence, actions, activation_lineage):
        self.ctx = ctx
        self.evidence = evidence
        self.actions = actions
        self.activation_lineage = activation_lineage

    @property
    def authorization_id(self) -> str:
        return self.evidence.authorization_id


def _evaluate(ctx, *, now: datetime = P9C_NOW) -> ConfirmRollbackAuthorizationEvidence:
    return evaluate_confirm_rollback_authorization(
        ctx.candidate,
        replay_confirm_authorization_journal(ctx.authorization_journal),
        replay_ranking_activation_journal(ctx.activation_journal),
        now=now,
    )


def _snapshot(ctx, evidence) -> AuthorizationContext:
    return AuthorizationContext(
        ctx=ctx,
        evidence=evidence,
        actions=read_confirm_authorization_journal(ctx.authorization_journal),
        activation_lineage=read_ranking_activation_journal(ctx.activation_journal),
    )


def authorized_context_p9g(tmp_path, *, reviewer: str = "alice") -> AuthorizationContext:
    """Two APPROVEs, evidence cut at the end of the journal."""
    from backend.tests.p9c_fixtures import authorize

    ctx = confirm_candidate_context(tmp_path, reviewer=reviewer)
    authorize(ctx.authorization_journal, ctx.candidate)
    return _snapshot(ctx, _evaluate(ctx))


def pending_context(tmp_path, *, reviewer: str = "alice") -> AuthorizationContext:
    """A single APPROVE: the authorization was never granted."""
    ctx = confirm_candidate_context(tmp_path, reviewer=reviewer)
    record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="alice")
    return _snapshot(ctx, _evaluate(ctx))


def withdrawn_after_evidence_context(tmp_path) -> AuthorizationContext:
    """AUTHORIZED evidence, then a WITHDRAW appended to the journal afterwards."""
    from backend.tests.p9c_fixtures import authorize

    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx)  # snapshot taken here, before the withdrawal
    record_action(
        ctx.authorization_journal,
        ctx.candidate,
        "WITHDRAW",
        operator_name="carol",
        now=P9C_NOW + timedelta(hours=2),
    )
    return _snapshot(ctx, evidence)


def rejected_after_evidence_context(tmp_path) -> AuthorizationContext:
    """A single APPROVE, evidence cut, then a REJECT appended afterwards."""
    ctx = confirm_candidate_context(tmp_path)
    record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="alice")
    evidence = _evaluate(ctx)
    record_action(
        ctx.authorization_journal,
        ctx.candidate,
        "REJECT",
        operator_name="dana",
        reason="not needed",
        now=P9C_NOW + timedelta(hours=1),
    )
    return _snapshot(ctx, evidence)


async def record_authorization(session, item: AuthorizationContext, *, now: datetime = P9G_NOW):
    repository = ConfirmAuthorizationRepository(session)
    receipt = await repository.record_authorization(
        item.evidence,
        actions=item.actions,
        activation_lineage=item.activation_lineage,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9G_NOW",
    "P9G_AFTER_TTL",
    "AuthorizationContext",
    "authorized_context_p9g",
    "pending_context",
    "withdrawn_after_evidence_context",
    "rejected_after_evidence_context",
    "record_authorization",
]
