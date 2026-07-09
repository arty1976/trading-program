"""P9J fixtures: real P9I RESET apply evidence plus both lineages."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    read_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_transition_applier import (
    apply_reset_transition,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)
from backend.tests.p9i_fixtures import P9I_NOW, authorized_reset_apply_context


P9J_NOW = datetime(2026, 7, 8, 20, 0, tzinfo=P9I_NOW.tzinfo)


class ResetPersistenceContext:
    def __init__(
        self,
        *,
        item,
        evidence,
        transition,
        transition_lineage,
        authorization_lineage,
        stored_close,
    ):
        self.item = item
        self.evidence = evidence
        self.transition = transition
        self.transition_lineage = transition_lineage
        self.authorization_lineage = authorization_lineage
        self.stored_close = stored_close

    @property
    def apply_id(self) -> str:
        return self.evidence.apply_id

    @property
    def activation_journal(self) -> Path:
        return self.item.activation_journal

    @property
    def authorization_journal(self) -> Path:
        return self.item.authorization_journal


def _lineage_up_to(journal: Path, transition_id: str | None):
    chain = read_ranking_activation_journal(journal)
    if transition_id is None:
        return chain
    index = next(i for i, t in enumerate(chain) if t.transition_id == transition_id)
    return chain[: index + 1]


async def applied_reset_context(session, tmp_path, *, operator: str = "alice"):
    item = await authorized_reset_apply_context(session, tmp_path)
    result = await apply_reset_transition(
        session,
        item.authorization,
        activation_journal_path=item.activation_journal,
        authorization_journal_path=item.authorization_journal,
        applier_operator_name=operator,
        reason="prepare next rollout",
        now=P9I_NOW,
    )
    evidence = result.evidence
    assert evidence.transition_applied is True
    stored_close = await ConfirmTransitionRepository(session).get_apply(
        evidence.close_apply_id
    )
    assert stored_close is not None
    return ResetPersistenceContext(
        item=item,
        evidence=evidence,
        transition=result.transition,
        transition_lineage=_lineage_up_to(
            item.activation_journal, evidence.applied_transition_id
        ),
        authorization_lineage=read_reset_authorization_journal(
            item.authorization_journal
        ),
        stored_close=stored_close,
    )


async def blocked_reset_context(session, tmp_path, *, operator: str = "mallory"):
    item = await authorized_reset_apply_context(session, tmp_path)
    result = await apply_reset_transition(
        session,
        item.authorization,
        activation_journal_path=item.activation_journal,
        authorization_journal_path=item.authorization_journal,
        applier_operator_name=operator,
        reason="not an approver",
        now=P9I_NOW,
    )
    evidence = result.evidence
    assert evidence.transition_applied is False
    stored_close = await ConfirmTransitionRepository(session).get_apply(
        evidence.close_apply_id
    )
    assert stored_close is not None
    return ResetPersistenceContext(
        item=item,
        evidence=evidence,
        transition=result.transition,
        transition_lineage=_lineage_up_to(
            item.activation_journal,
            evidence.current_activation_transition_id
            if evidence.head_is_confirm_rollback
            else None,
        ),
        authorization_lineage=read_reset_authorization_journal(
            item.authorization_journal
        ),
        stored_close=stored_close,
    )


async def record_reset_apply(
    session,
    item: ResetPersistenceContext,
    *,
    now: datetime = P9J_NOW,
):
    receipt = await ResetTransitionRepository(session).record_apply(
        item.evidence,
        transition_lineage=item.transition_lineage,
        authorization_lineage=item.authorization_lineage,
        stored_close=item.stored_close,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9J_NOW",
    "ResetPersistenceContext",
    "applied_reset_context",
    "blocked_reset_context",
    "record_reset_apply",
]
