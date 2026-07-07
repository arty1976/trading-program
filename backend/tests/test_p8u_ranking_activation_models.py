from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    ALLOWED_ACTIVATION_TRANSITIONS,
    CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION,
    DUAL_OPERATOR_ACTIONS,
    GATE_REQUIRED_ACTIONS,
    INITIAL_ACTIVATION_STATE,
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
    ranking_activation_transition_fingerprint,
)
from backend.tests.p8u_fixtures import (
    FULL_LIFECYCLE,
    P8U_NOW,
    operator,
    transition_chain,
)


def test_schema_version_and_initial_state():
    assert CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION == "p8u.v1"
    assert INITIAL_ACTIVATION_STATE is RankingRolloutActivationState.DISABLED


def test_five_states_and_no_live_output_mode():
    assert {item.value for item in RankingRolloutActivationState} == {
        "DISABLED",
        "DRY_RUN_ARMED",
        "SHADOW_ACTIVE",
        "ROLLBACK_REQUESTED",
        "ROLLED_BACK",
    }
    # only non-authoritative output modes exist — no LIVE / REPLACEMENT mode
    assert {item.value for item in RankingRolloutOutputMode} == {
        "NONE",
        "DRY_RUN",
        "DUAL_WRITE_SHADOW",
        "LEGACY_ONLY",
    }


def test_transition_table_covers_every_state():
    assert len(ALLOWED_ACTIVATION_TRANSITIONS) == len(RankingActivationAction)
    for state in RankingRolloutActivationState:
        assert state in ACTIVATION_OUTPUT_MODES
    assert GATE_REQUIRED_ACTIONS == (
        RankingActivationAction.ARM_DRY_RUN,
        RankingActivationAction.ACTIVATE_SHADOW,
    )
    assert DUAL_OPERATOR_ACTIONS == (RankingActivationAction.ACTIVATE_SHADOW,)


def test_evidence_id_binds_to_fingerprint():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    assert evidence.transition_id == "CRAT-" + evidence.output_fingerprint[:24]
    assert (
        ranking_activation_transition_fingerprint(evidence)
        == evidence.output_fingerprint
    )


def test_evidence_flags_pinned_false():
    evidence = transition_chain(FULL_LIFECYCLE)[1]  # SHADOW_ACTIVE
    for field in (
        "ranking_application_allowed",
        "ranking_replacement_allowed",
        "candidate_selection_replacement_allowed",
        "adopted_ranking_authoritative",
        "target_weight_replacement_allowed",
        "order_intent_allowed",
        "paper_order_allowed",
        "oms_draft_allowed",
        "rollback_execution_allowed",
        "submitted",
        "order_submission_allowed",
    ):
        assert getattr(evidence, field) is False, field
    assert evidence.network_calls == 0


def test_model_rejects_disallowed_transition_pair():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    payload = evidence.model_dump(mode="python")
    payload["from_state"] = "SHADOW_ACTIVE"  # ARM_DRY_RUN only from DISABLED
    with pytest.raises(ValidationError, match="transition not allowed"):
        type(evidence).model_validate(payload)


def test_model_rejects_output_mode_mismatch():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    payload = evidence.model_dump(mode="python")
    payload["output_mode"] = "DUAL_WRITE_SHADOW"  # DRY_RUN_ARMED must be DRY_RUN
    with pytest.raises(ValidationError, match="output mode mismatch"):
        type(evidence).model_validate(payload)


def test_model_rejects_broken_sequence_invariant():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    payload = evidence.model_dump(mode="python")
    payload["sequence_index"] = 3  # index > 0 without previous_transition_id
    with pytest.raises(ValidationError, match="previous_transition_id"):
        type(evidence).model_validate(payload)


def test_model_requires_gate_binding_for_arm():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    payload = evidence.model_dump(mode="python")
    payload["source_gate_id"] = None
    payload["source_gate_fingerprint"] = None
    with pytest.raises(ValidationError, match="promotion gate binding"):
        type(evidence).model_validate(payload)


def test_model_requires_co_operator_for_shadow_activation():
    evidence = transition_chain(FULL_LIFECYCLE)[1]
    payload = evidence.model_dump(mode="python")
    payload["co_operator_action"] = None
    with pytest.raises(ValidationError, match="co-signing operator"):
        type(evidence).model_validate(payload)


def test_model_rejects_tampered_fingerprint():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    payload = evidence.model_dump(mode="python")
    payload["reason_codes"] = ["P8U_TAMPERED"]
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        type(evidence).model_validate(payload)


def test_operator_action_fingerprint_and_awareness():
    action = operator(RankingActivationAction.DISARM)
    tampered = action.model_dump(mode="python")
    tampered["operator_name"] = "someone-else"
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        type(action).model_validate(tampered)
    naive = action.model_dump(mode="python")
    naive["approved_at"] = datetime(2026, 7, 6, 15, 0)
    with pytest.raises(ValidationError, match="timezone-aware"):
        type(action).model_validate(naive)


def test_operator_action_rejects_blank_text():
    with pytest.raises((ValidationError, ValueError)):
        operator(RankingActivationAction.DISARM, name="   ")
