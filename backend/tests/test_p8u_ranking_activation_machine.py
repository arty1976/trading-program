from __future__ import annotations

from datetime import datetime

import pytest

from backend.portfolio.factor_candidate_ranking_activation_machine import (
    CandidateRankingActivationBuildError,
    build_ranking_activation_transition,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction as A,
    RankingRolloutActivationState as S,
    RankingRolloutOutputMode as M,
)
from backend.tests.p8u_fixtures import (
    FULL_LIFECYCLE,
    P8U_NOW,
    blocked_gate,
    operator,
    ready_gate,
    transition_chain,
)


def test_full_lifecycle_states_and_output_modes():
    chain = transition_chain(FULL_LIFECYCLE)
    observed = [
        (item.action, item.from_state, item.to_state, item.output_mode)
        for item in chain
    ]
    assert observed == [
        (A.ARM_DRY_RUN, S.DISABLED, S.DRY_RUN_ARMED, M.DRY_RUN),
        (A.ACTIVATE_SHADOW, S.DRY_RUN_ARMED, S.SHADOW_ACTIVE, M.DUAL_WRITE_SHADOW),
        (A.REQUEST_ROLLBACK, S.SHADOW_ACTIVE, S.ROLLBACK_REQUESTED, M.LEGACY_ONLY),
        (A.CONFIRM_ROLLBACK, S.ROLLBACK_REQUESTED, S.ROLLED_BACK, M.NONE),
        (A.RESET, S.ROLLED_BACK, S.DISABLED, M.NONE),
    ]
    assert [item.sequence_index for item in chain] == [0, 1, 2, 3, 4]
    for previous, current in zip(chain, chain[1:]):
        assert current.previous_transition_id == previous.transition_id


def test_disarm_returns_to_disabled():
    chain = transition_chain([A.ARM_DRY_RUN, A.DISARM])
    assert chain[-1].to_state is S.DISABLED
    assert chain[-1].output_mode is M.NONE


def test_naive_now_rejected():
    with pytest.raises(CandidateRankingActivationBuildError, match="P8U_TIME_NOT_AWARE"):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN,
            now=datetime(2026, 7, 6, 15, 0),
            operator_action=operator(A.ARM_DRY_RUN),
            p8t_gate=ready_gate(),
        )


def test_invalid_transition_from_initial_state():
    for action in (A.ACTIVATE_SHADOW, A.REQUEST_ROLLBACK, A.CONFIRM_ROLLBACK, A.RESET, A.DISARM):
        with pytest.raises(
            CandidateRankingActivationBuildError, match="P8U_INVALID_TRANSITION"
        ):
            build_ranking_activation_transition(
                action,
                now=P8U_NOW,
                operator_action=operator(action),
                co_operator_action=operator(action, name="risk-op"),
                p8t_gate=ready_gate(),
            )


def test_invalid_transition_from_shadow_active():
    chain = transition_chain([A.ARM_DRY_RUN, A.ACTIVATE_SHADOW])
    with pytest.raises(CandidateRankingActivationBuildError, match="P8U_INVALID_TRANSITION"):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN,
            now=P8U_NOW,
            operator_action=operator(A.ARM_DRY_RUN),
            previous_transition=chain[-1],
            p8t_gate=ready_gate(),
        )


def test_operator_action_must_match_transition_action():
    with pytest.raises(
        CandidateRankingActivationBuildError, match="P8U_OPERATOR_ACTION_MISMATCH"
    ):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN,
            now=P8U_NOW,
            operator_action=operator(A.DISARM),
            p8t_gate=ready_gate(),
        )


def test_final_activation_requires_distinct_co_operator():
    armed = transition_chain([A.ARM_DRY_RUN])[-1]
    with pytest.raises(
        CandidateRankingActivationBuildError,
        match="P8U_FINAL_ACTIVATION_DUAL_OPERATOR_REQUIRED",
    ):
        build_ranking_activation_transition(
            A.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=operator(A.ACTIVATE_SHADOW),
            previous_transition=armed,
            p8t_gate=ready_gate(),
        )
    with pytest.raises(
        CandidateRankingActivationBuildError,
        match="P8U_FINAL_ACTIVATION_DUAL_OPERATOR_REQUIRED",
    ):
        build_ranking_activation_transition(
            A.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=operator(A.ACTIVATE_SHADOW),
            co_operator_action=operator(A.ACTIVATE_SHADOW),  # same operator name
            previous_transition=armed,
            p8t_gate=ready_gate(),
        )


def test_gate_required_for_arm_and_activate():
    with pytest.raises(
        CandidateRankingActivationBuildError, match="P8U_SOURCE_GATE_REQUIRED"
    ):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN, now=P8U_NOW, operator_action=operator(A.ARM_DRY_RUN)
        )


def test_blocked_gate_rejected():
    with pytest.raises(
        CandidateRankingActivationBuildError, match="P8U_SOURCE_GATE_NOT_READY"
    ):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN,
            now=P8U_NOW,
            operator_action=operator(A.ARM_DRY_RUN),
            p8t_gate=blocked_gate(),
        )


def test_activation_gate_must_match_armed_gate():
    from backend.tests.p8s_execution_fixtures import observed_evidence
    from backend.tests.p8u_fixtures import built_gate

    armed = transition_chain([A.ARM_DRY_RUN])[-1]
    # a READY gate built from a different canary execution has a different id
    different = built_gate(evidence=observed_evidence(seed="alternate"))
    assert different.gate_id != armed.source_gate_id
    with pytest.raises(
        CandidateRankingActivationBuildError, match="P8U_GATE_BINDING_MISMATCH"
    ):
        build_ranking_activation_transition(
            A.ACTIVATE_SHADOW,
            now=P8U_NOW,
            operator_action=operator(A.ACTIVATE_SHADOW),
            co_operator_action=operator(A.ACTIVATE_SHADOW, name="risk-op"),
            previous_transition=armed,
            p8t_gate=different,
        )


def test_non_gated_transitions_inherit_lineage():
    chain = transition_chain(FULL_LIFECYCLE)
    rollback_requested = chain[2]
    assert rollback_requested.source_gate_id == chain[0].source_gate_id
    assert rollback_requested.adoption_id == chain[0].adoption_id
    assert rollback_requested.policy_fingerprint == chain[0].policy_fingerprint


def test_selection_replacement_request_forbidden():
    with pytest.raises(
        CandidateRankingActivationBuildError,
        match="P8U_SELECTION_REPLACEMENT_FORBIDDEN",
    ):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN,
            now=P8U_NOW,
            operator_action=operator(A.ARM_DRY_RUN),
            p8t_gate=ready_gate(),
            candidate_selection_replacement_requested=True,
        )
    with pytest.raises(
        CandidateRankingActivationBuildError,
        match="P8U_SELECTION_REPLACEMENT_FORBIDDEN",
    ):
        build_ranking_activation_transition(
            A.ARM_DRY_RUN,
            now=P8U_NOW,
            operator_action=operator(A.ARM_DRY_RUN),
            p8t_gate=ready_gate(),
            adopted_ranking_authoritative_requested=True,
        )


def test_rollback_execution_request_forbidden():
    chain = transition_chain([A.ARM_DRY_RUN, A.ACTIVATE_SHADOW, A.REQUEST_ROLLBACK])
    with pytest.raises(
        CandidateRankingActivationBuildError, match="P8U_ROLLBACK_EXECUTION_FORBIDDEN"
    ):
        build_ranking_activation_transition(
            A.CONFIRM_ROLLBACK,
            now=P8U_NOW,
            operator_action=operator(A.CONFIRM_ROLLBACK),
            previous_transition=chain[-1],
            rollback_execution_requested=True,
        )


def test_rollback_confirm_is_evidence_only():
    chain = transition_chain(FULL_LIFECYCLE)
    rolled_back = chain[3]
    assert rolled_back.to_state is S.ROLLED_BACK
    assert rolled_back.rollback_execution_allowed is False
    assert rolled_back.candidate_selection_replacement_allowed is False
