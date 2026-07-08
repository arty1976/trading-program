"""P9D fixtures: the full P8U -> P8Y -> P8Z -> P9A -> P9B -> P9C chain.

Everything upstream is genuine: a real P8U journal driven to ROLLBACK_REQUESTED by
a real P9A apply, persisted by P9B with a CONFIRM review that raises the ``CRCC``
candidate, and authorized by two distinct operators through the P9C gate. P9D
therefore runs against fingerprint- and chain-consistent inputs.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_authorization_gate import (
    evaluate_confirm_rollback_authorization,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_review import (
    submit_rollback_transition_review,
)
from backend.tests.p9b_fixtures import P9B_NOW, applied_context, record_apply
from backend.tests.p9c_fixtures import P9C_NOW, authorize


P9D_NOW = datetime(2026, 7, 8, 15, 0, tzinfo=P9C_NOW.tzinfo)


class ConfirmApplyContext:
    def __init__(self, *, applied, activation_journal: Path, authorization_journal: Path,
                 authorization: ConfirmRollbackAuthorizationEvidence):
        self.applied = applied
        self.activation_journal = activation_journal
        self.authorization_journal = authorization_journal
        self.authorization = authorization

    @property
    def apply_id(self) -> str:
        return self.applied.apply_id


async def authorized_confirm_context(session, tmp_path, *, reviewer: str = "alice"):
    """P8U at ROLLBACK_REQUESTED, P9B CONFIRM_ROLLBACK_CANDIDATE, P9C AUTHORIZED."""
    applied = applied_context(tmp_path)
    await record_apply(session, applied)
    await submit_rollback_transition_review(
        session,
        applied.apply_id,
        operator_name=reviewer,
        decision="CONFIRM",
        reason="rollback request looks right",
        now=P9B_NOW,
    )
    await session.commit()

    from backend.portfolio.factor_candidate_rollback_transition_repository import (
        RollbackTransitionRepository,
    )

    stored = await RollbackTransitionRepository(session).get_apply(applied.apply_id)
    candidate = stored.confirm_candidates[0]

    authorization_journal = tmp_path / "confirm-authorization.jsonl"
    authorize(authorization_journal, candidate, now=P9C_NOW)
    authorization = evaluate_confirm_rollback_authorization(
        candidate,
        replay_confirm_authorization_journal(authorization_journal),
        replay_ranking_activation_journal(applied.ctx.activation_journal),
        now=P9C_NOW,
    )
    return ConfirmApplyContext(
        applied=applied,
        activation_journal=applied.ctx.activation_journal,
        authorization_journal=authorization_journal,
        authorization=authorization,
    )


async def dispute_the_apply(session, ctx: ConfirmApplyContext, *, operator: str = "bob"):
    """Record a P9B DISPUTE after the P9C approvals were already collected."""
    await submit_rollback_transition_review(
        session,
        ctx.apply_id,
        operator_name=operator,
        decision="DISPUTE",
        reason="the rollback request was wrong after all",
        now=P9B_NOW,
    )
    await session.commit()


def alternate_rollback_requested_chain():
    """A different ROLLBACK_REQUESTED head with the same gate/adoption lineage.

    Only the CRAT transition id differs, so an authorization bound to the primary
    chain fails the transition-id binding while adoption, source gate and the
    ROLLBACK_REQUESTED state all still match.
    """
    from backend.portfolio.factor_candidate_ranking_activation_machine import (
        build_ranking_activation_transition,
    )
    from backend.portfolio.factor_candidate_ranking_activation_models import (
        RankingActivationAction,
    )
    from backend.tests.p9a_fixtures import P8Y_NOW, shadow_active_chain
    from backend.tests.p8u_fixtures import operator

    chain = shadow_active_chain()
    rollback = build_ranking_activation_transition(
        RankingActivationAction.REQUEST_ROLLBACK,
        now=P8Y_NOW,
        operator_action=operator(
            RankingActivationAction.REQUEST_ROLLBACK, name="other-rollback-op"
        ),
        previous_transition=chain[-1],
    )
    return [*chain, rollback]


def activation_transition_count(path: Path) -> int:
    return len(read_ranking_activation_journal(path))


__all__ = [
    "P9D_NOW",
    "ConfirmApplyContext",
    "authorized_confirm_context",
    "dispute_the_apply",
    "alternate_rollback_requested_chain",
    "activation_transition_count",
]
