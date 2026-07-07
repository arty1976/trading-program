"""P8U fixtures: P8T promotion-gate sources + activation-machine helpers.

Reuses the P8T fixtures to build real ``CandidateRankingRolloutGateEvidence``
inputs (READY and BLOCKED variants) and provides small deterministic helpers
for operator actions and full transition chains.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
    make_ranking_activation_operator_action,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingActivationOperatorAction,
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    ranking_rollout_p8r_execution_from_document,
    ranking_rollout_p8s_source_from_document,
)
from backend.portfolio.factor_candidate_ranking_rollout_export import (
    export_candidate_ranking_rollout_json,
)
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    build_candidate_ranking_rollout_gate,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.tests.p8t_fixtures import P8T_NOW, rollout_context


KST = ZoneInfo("Asia/Seoul")
P8U_NOW = datetime(2026, 7, 6, 15, 0, tzinfo=KST)


def built_gate(**config_updates) -> CandidateRankingRolloutGateEvidence:
    ctx = rollout_context(**config_updates)
    return build_candidate_ranking_rollout_gate(
        ranking_rollout_p8s_source_from_document(ctx.p8s_document),
        ranking_rollout_p8r_execution_from_document(ctx.p8r_document),
        ctx.config,
        now=P8T_NOW,
    )


def ready_gate() -> CandidateRankingRolloutGateEvidence:
    return built_gate()


def blocked_gate() -> CandidateRankingRolloutGateEvidence:
    return built_gate(min_approved_canary_days=20)


def ready_gate_document() -> dict:
    return export_candidate_ranking_rollout_json(ready_gate())


def operator(
    action: RankingActivationAction,
    *,
    name: str = "primary-op",
    reason: str = "activation test",
) -> RankingActivationOperatorAction:
    return make_ranking_activation_operator_action(
        action, operator_name=name, reason=reason, approved_at=P8U_NOW
    )


def transition_chain(
    actions: list[RankingActivationAction],
    *,
    gate: CandidateRankingRolloutGateEvidence | None = None,
) -> list[RankingRolloutActivationTransitionEvidence]:
    """Build a valid chain, supplying the gate and co-sign where required."""

    gate = gate if gate is not None else ready_gate()
    chain: list[RankingRolloutActivationTransitionEvidence] = []
    previous = None
    for action in actions:
        needs_gate = action in (
            RankingActivationAction.ARM_DRY_RUN,
            RankingActivationAction.ACTIVATE_SHADOW,
        )
        co = (
            operator(action, name="risk-op", reason="co-sign")
            if action is RankingActivationAction.ACTIVATE_SHADOW
            else None
        )
        evidence = build_ranking_activation_transition(
            action,
            now=P8U_NOW,
            operator_action=operator(action),
            co_operator_action=co,
            previous_transition=previous,
            p8t_gate=gate if needs_gate else None,
        )
        chain.append(evidence)
        previous = evidence
    return chain


FULL_LIFECYCLE = [
    RankingActivationAction.ARM_DRY_RUN,
    RankingActivationAction.ACTIVATE_SHADOW,
    RankingActivationAction.REQUEST_ROLLBACK,
    RankingActivationAction.CONFIRM_ROLLBACK,
    RankingActivationAction.RESET,
]


__all__ = [
    "KST",
    "P8U_NOW",
    "FULL_LIFECYCLE",
    "built_gate",
    "ready_gate",
    "blocked_gate",
    "ready_gate_document",
    "operator",
    "transition_chain",
]
