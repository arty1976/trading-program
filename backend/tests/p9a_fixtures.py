"""P9A fixtures: a real P8U -> P8Y -> P8Z chain ending in an AUTHORIZED evidence.

The whole upstream chain is genuine: a real P8U activation journal is driven to
SHADOW_ACTIVE with the P8U machine, a P8Y breach summary is bound to that
journal's head (CRAT / FSA / CRRG), escalated into a rollback review candidate,
and two distinct operators authorize it through the P8Z gate. P9A therefore runs
against fingerprint-consistent, chain-linked inputs rather than synthetic stubs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureRunMode,
    TradingDayCaptureStatus,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    RankingRollbackReviewCandidate,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    build_rollback_review_candidate,
)
from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    append_ranking_activation_transition,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    evaluate_request_rollback_authorization,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
)
from backend.tests.p8u_fixtures import operator, ready_gate, transition_chain
from backend.tests.p8y_fixtures import _entry, build_summary, make_review
from backend.tests.p8z_fixtures import authorize


KST = ZoneInfo("Asia/Seoul")
P8Y_NOW = datetime(2026, 7, 8, 10, 0, tzinfo=KST)
P8Z_NOW = datetime(2026, 7, 8, 11, 0, tzinfo=KST)
P9A_NOW = datetime(2026, 7, 8, 12, 0, tzinfo=KST)

DAY_1 = date(2026, 7, 3)
DAY_2 = date(2026, 7, 6)
DAY_3 = date(2026, 7, 7)


def shadow_active_chain() -> list[RankingRolloutActivationTransitionEvidence]:
    """A real P8U chain: DISABLED -> DRY_RUN_ARMED -> SHADOW_ACTIVE."""
    return transition_chain(
        [RankingActivationAction.ARM_DRY_RUN, RankingActivationAction.ACTIVATE_SHADOW]
    )


def alternate_shadow_active_chain() -> list[RankingRolloutActivationTransitionEvidence]:
    """A different SHADOW_ACTIVE head with the same gate/adoption lineage.

    Only the CRAT transition id differs, so a candidate bound to the primary chain
    fails the transition-id binding while adoption and source gate still match.
    """
    gate = ready_gate()
    arm = transition_chain([RankingActivationAction.ARM_DRY_RUN], gate=gate)[0]
    activate = build_ranking_activation_transition(
        RankingActivationAction.ACTIVATE_SHADOW,
        now=P8Y_NOW,
        operator_action=operator(
            RankingActivationAction.ACTIVATE_SHADOW, name="other-primary-op"
        ),
        co_operator_action=operator(
            RankingActivationAction.ACTIVATE_SHADOW, name="other-risk-op"
        ),
        previous_transition=arm,
        p8t_gate=gate,
    )
    return [arm, activate]


def write_activation_journal(
    path: Path, chain: list[RankingRolloutActivationTransitionEvidence]
) -> Path:
    for transition in chain:
        append_ranking_activation_transition(path, transition)
    return path


def bound_candidate(
    head: RankingRolloutActivationTransitionEvidence,
) -> RankingRollbackReviewCandidate:
    """A P8Y rollback review candidate bound to this P8U journal head."""
    entries = [
        _entry(DAY_1, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED"),
        _entry(DAY_2, TradingDayCaptureStatus.BREACH_FLAGGED, "P8X_SHADOW_BREACH"),
        _entry(DAY_3, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED"),
    ]
    summary = build_summary(
        entries,
        run_mode=DailyCaptureRunMode.EXECUTE,
        shadow_active=True,
        reason_codes=["P8X_BREACH_FLAGGED"],
        activation_transition_id=head.transition_id,
        source_gate_id=head.source_gate_id,
        adoption_id=head.adoption_id,
    )
    review = make_review(summary.summary_id, "ESCALATE", now=P8Y_NOW)
    candidate = build_rollback_review_candidate(summary, review, now=P8Y_NOW)
    assert candidate is not None
    return candidate


class RollbackContext:
    def __init__(
        self,
        *,
        activation_journal: Path,
        authorization_journal: Path,
        chain: list[RankingRolloutActivationTransitionEvidence],
        candidate: RankingRollbackReviewCandidate,
        authorization: RequestRollbackAuthorizationEvidence,
    ) -> None:
        self.activation_journal = activation_journal
        self.authorization_journal = authorization_journal
        self.chain = chain
        self.head = chain[-1]
        self.candidate = candidate
        self.authorization = authorization


def authorized_context(tmp_path, *, now: datetime = P8Z_NOW) -> RollbackContext:
    """Full P8U(SHADOW_ACTIVE) -> P8Y(candidate) -> P8Z(AUTHORIZED) chain."""
    activation_journal = tmp_path / "activation.jsonl"
    authorization_journal = tmp_path / "authorization.jsonl"
    chain = shadow_active_chain()
    write_activation_journal(activation_journal, chain)
    candidate = bound_candidate(chain[-1])
    authorize(authorization_journal, candidate, now=now)
    authorization = evaluate_request_rollback_authorization(
        candidate,
        replay_rollback_authorization_journal(authorization_journal),
        replay_ranking_activation_journal(activation_journal),
        now=now,
    )
    return RollbackContext(
        activation_journal=activation_journal,
        authorization_journal=authorization_journal,
        chain=chain,
        candidate=candidate,
        authorization=authorization,
    )


def activation_transition_count(path: Path) -> int:
    from backend.portfolio.factor_candidate_ranking_activation_manifest import (
        read_ranking_activation_journal,
    )

    return len(read_ranking_activation_journal(path))


__all__ = [
    "KST",
    "P8Y_NOW",
    "P8Z_NOW",
    "P9A_NOW",
    "shadow_active_chain",
    "alternate_shadow_active_chain",
    "write_activation_journal",
    "bound_candidate",
    "RollbackContext",
    "authorized_context",
    "activation_transition_count",
]
