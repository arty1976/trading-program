"""P9F fixtures: real P8Z authorization evidence, journal, and P8U lineage.

The chain upstream is genuine: a real P8U journal at SHADOW_ACTIVE, a P8Y candidate
bound to its head, and a P8Z two-operator authorization. The ``*_after_evidence``
builders then append a WITHDRAW / REJECT to the journal **after** the evidence was
cut -- exactly the post-hoc revocation P9F exists to make auditable.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    evaluate_request_rollback_authorization,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    read_rollback_authorization_journal,
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_rollback_authorization_repository import (
    RollbackAuthorizationRepository,
)
from backend.tests.p8z_fixtures import P8Z_NOW, record_action
from backend.tests.p9a_fixtures import authorized_context


P9F_NOW = datetime(2026, 7, 8, 12, 0, tzinfo=P8Z_NOW.tzinfo)
P9F_AFTER_TTL = P8Z_NOW + timedelta(hours=25)


class AuthorizationContext:
    def __init__(self, *, ctx, evidence, actions, activation_lineage):
        self.ctx = ctx
        self.evidence = evidence
        self.actions = actions
        self.activation_lineage = activation_lineage

    @property
    def authorization_id(self) -> str:
        return self.evidence.authorization_id


def _evaluate(ctx, *, now: datetime = P8Z_NOW) -> RequestRollbackAuthorizationEvidence:
    return evaluate_request_rollback_authorization(
        ctx.candidate,
        replay_rollback_authorization_journal(ctx.authorization_journal),
        replay_ranking_activation_journal(ctx.activation_journal),
        now=now,
    )


def _snapshot(ctx, evidence) -> AuthorizationContext:
    return AuthorizationContext(
        ctx=ctx,
        evidence=evidence,
        actions=read_rollback_authorization_journal(ctx.authorization_journal),
        activation_lineage=read_ranking_activation_journal(ctx.activation_journal),
    )


def authorized_context_p9f(tmp_path) -> AuthorizationContext:
    """Two APPROVEs, evidence cut at the end of the journal."""
    ctx = authorized_context(tmp_path)
    return _snapshot(ctx, _evaluate(ctx))


def pending_context(tmp_path) -> AuthorizationContext:
    """A single APPROVE: the authorization was never granted."""
    from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
        build_rollback_review_candidate,
    )
    from backend.tests.p8y_fixtures import P8Y_NOW, make_review
    from backend.tests.p9a_fixtures import bound_candidate, shadow_active_chain, write_activation_journal

    activation_journal = tmp_path / "activation.jsonl"
    chain = shadow_active_chain()
    write_activation_journal(activation_journal, chain)
    candidate = bound_candidate(chain[-1])

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.activation_journal = activation_journal
    ctx.authorization_journal = tmp_path / "authorization.jsonl"
    ctx.candidate = candidate
    record_action(ctx.authorization_journal, candidate, "APPROVE", operator_name="alice")
    return _snapshot(ctx, _evaluate(ctx))


def withdrawn_after_evidence_context(tmp_path) -> AuthorizationContext:
    """AUTHORIZED evidence, then a WITHDRAW appended to the journal afterwards."""
    ctx = authorized_context(tmp_path)
    evidence = _evaluate(ctx)  # snapshot taken here, before the withdrawal
    record_action(
        ctx.authorization_journal,
        ctx.candidate,
        "WITHDRAW",
        operator_name="carol",
        now=P8Z_NOW + timedelta(hours=2),
    )
    return _snapshot(ctx, evidence)


def rejected_after_evidence_context(tmp_path) -> AuthorizationContext:
    """A single APPROVE, evidence cut, then a REJECT appended afterwards."""
    partial = pending_context(tmp_path)
    record_action(
        partial.ctx.authorization_journal,
        partial.ctx.candidate,
        "REJECT",
        operator_name="dana",
        reason="not needed",
        now=P8Z_NOW + timedelta(hours=1),
    )
    return _snapshot(partial.ctx, partial.evidence)


async def record_authorization(session, item: AuthorizationContext, *, now: datetime = P9F_NOW):
    repository = RollbackAuthorizationRepository(session)
    receipt = await repository.record_authorization(
        item.evidence,
        actions=item.actions,
        activation_lineage=item.activation_lineage,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9F_NOW",
    "P9F_AFTER_TTL",
    "AuthorizationContext",
    "authorized_context_p9f",
    "pending_context",
    "withdrawn_after_evidence_context",
    "rejected_after_evidence_context",
    "record_authorization",
]
