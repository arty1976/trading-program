"""P9O fixtures: real P9N ADTE evidence plus CRAT/NSAA lineages."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_arm_dry_run_transition_applier import (
    apply_arm_dry_run_transition,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    build_new_rollout_start_authorization_action,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    append_new_rollout_start_authorization_action,
    read_new_rollout_start_authorization_journal,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.tests.p9n_fixtures import (
    P9N_NOW,
    authorized_arm_dry_run_apply_context,
)


P9O_NOW = datetime(2026, 7, 9, 1, 0, tzinfo=P9N_NOW.tzinfo)


class ArmDryRunPersistenceContext:
    def __init__(
        self,
        *,
        item,
        evidence,
        transition,
        transition_lineage,
        authorization_lineage,
        source_gate,
    ) -> None:
        self.item = item
        self.evidence = evidence
        self.transition = transition
        self.transition_lineage = transition_lineage
        self.authorization_lineage = authorization_lineage
        self.source_gate = source_gate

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


async def applied_arm_dry_run_context(session, tmp_path, *, operator: str = "alice"):
    item = await authorized_arm_dry_run_apply_context(session, session, tmp_path)
    result = await apply_arm_dry_run_transition(
        session,
        item.authorization,
        activation_journal_path=item.activation_journal,
        authorization_journal_path=item.authorization_journal,
        source_gate=item.source_gate,
        applier_operator_name=operator,
        reason="arm dry-run",
        now=P9N_NOW,
    )
    evidence = result.evidence
    assert evidence.transition_applied is True
    transition_lineage = _lineage_up_to(
        item.activation_journal, evidence.applied_transition_id
    )
    return ArmDryRunPersistenceContext(
        item=item,
        evidence=evidence,
        transition=result.transition,
        transition_lineage=transition_lineage,
        authorization_lineage=read_new_rollout_start_authorization_journal(
            item.authorization_journal
        ),
        source_gate=item.source_gate,
    )


async def blocked_arm_dry_run_context(
    session, tmp_path, *, operator: str = "mallory"
):
    item = await authorized_arm_dry_run_apply_context(session, session, tmp_path)
    result = await apply_arm_dry_run_transition(
        session,
        item.authorization,
        activation_journal_path=item.activation_journal,
        authorization_journal_path=item.authorization_journal,
        source_gate=item.source_gate,
        applier_operator_name=operator,
        reason="blocked apply",
        now=P9N_NOW,
    )
    evidence = result.evidence
    assert evidence.transition_applied is False
    transition_lineage = _lineage_up_to(
        item.activation_journal, evidence.observed_pre_apply_head
    )
    return ArmDryRunPersistenceContext(
        item=item,
        evidence=evidence,
        transition=result.transition,
        transition_lineage=transition_lineage,
        authorization_lineage=read_new_rollout_start_authorization_journal(
            item.authorization_journal
        ),
        source_gate=item.source_gate,
    )


def withdraw_authorization_after_apply(
    ctx: ArmDryRunPersistenceContext,
    *,
    operator_name: str = "carol",
    now: datetime = P9O_NOW + timedelta(minutes=5),
):
    state = replay_new_rollout_start_authorization_journal(ctx.authorization_journal)
    action = build_new_rollout_start_authorization_action(
        ctx.item.start_ctx.stored,
        NewRolloutStartAuthorizationAction.WITHDRAW,
        now=now,
        operator_name=operator_name,
        reason="post-apply withdrawal",
        journal_state=state,
        live_activation_lineage=ctx.transition_lineage[:-1],
    )
    append_new_rollout_start_authorization_action(ctx.authorization_journal, action)
    ctx.authorization_lineage = read_new_rollout_start_authorization_journal(
        ctx.authorization_journal
    )
    return action


async def record_arm_dry_run_apply(
    session,
    ctx: ArmDryRunPersistenceContext,
    *,
    now: datetime = P9O_NOW,
):
    receipt = await ArmDryRunTransitionRepository(session).record_apply(
        ctx.evidence,
        transition_lineage=ctx.transition_lineage,
        authorization_lineage=ctx.authorization_lineage,
        source_gate=ctx.source_gate,
        now=now,
    )
    await session.flush()
    return receipt


__all__ = [
    "P9O_NOW",
    "ArmDryRunPersistenceContext",
    "applied_arm_dry_run_context",
    "blocked_arm_dry_run_context",
    "record_arm_dry_run_apply",
    "withdraw_authorization_after_apply",
]
