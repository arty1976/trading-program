from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    PROPOSED_ACTION,
    PROPOSED_OUTPUT_MODE,
    PROPOSED_TO_STATE,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_OUTPUT_MODE,
    SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS,
    SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION,
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationBinding,
    ShadowActivationAuthorizationEvidence,
    ShadowActivationAuthorizationGovernanceMode,
    ShadowActivationAuthorizationLifecycle,
    ShadowActivationAuthorizationOperatorAction,
    ShadowActivationAuthorizationPolicy,
    ShadowActivationAuthorizationStatus,
    authorization_expires_at,
    earliest_confirm_at,
    shadow_activation_authorization_action_fingerprint,
    shadow_activation_authorization_fingerprint,
    shadow_activation_authorization_operator_fingerprint,
)


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 7, 9, 3, 0, tzinfo=KST)
COOLDOWN_AT = NOW + timedelta(seconds=600)
CONFIRM_AT = NOW + timedelta(minutes=30)
EXPIRES_AT = NOW + timedelta(seconds=86400)

OPERATOR = "op-shadow-owner"


def _policy(**overrides) -> ShadowActivationAuthorizationPolicy:
    return ShadowActivationAuthorizationPolicy.model_validate(
        {"designated_operator_principal_id": OPERATOR, **overrides}
    )


def _operator_action(
    action: ShadowActivationAuthorizationActionType,
    *,
    principal: str = OPERATOR,
    recorded_at: datetime = NOW,
) -> ShadowActivationAuthorizationOperatorAction:
    base = {
        "action": action,
        "operator_principal_id": principal,
        "operator_display_name": "Shadow Rollout Owner",
        "reason": "single operator two-step",
        "recorded_at": recorded_at,
    }
    return ShadowActivationAuthorizationOperatorAction(
        **base,
        action_fingerprint=shadow_activation_authorization_operator_fingerprint(base),
    )


def _binding(**overrides) -> ShadowActivationAuthorizationBinding:
    payload = {
        "readiness_id": "SARE-" + "a" * 24,
        "readiness_fingerprint": "b" * 64,
        "arm_dry_run_apply_id": "ADTE-" + "c" * 24,
        "arm_dry_run_apply_fingerprint": "d" * 64,
        "new_rollout_start_authorization_id": "NSAE-" + "e" * 24,
        "new_rollout_readiness_id": "NRRE-" + "f" * 24,
        "confirm_transition_id": "CRAT-" + "1" * 24,
        "reset_transition_id": "CRAT-" + "2" * 24,
        "arm_dry_run_transition_id": "CRAT-" + "3" * 24,
        "adoption_id": "FSA-" + "4" * 24,
        "source_gate_id": "CRRG-" + "5" * 24,
        "source_gate_fingerprint": "6" * 64,
        "policy_fingerprint": "7" * 64,
        "observed_activation_state": REQUIRED_ACTIVATION_STATE,
        "observed_output_mode": REQUIRED_OUTPUT_MODE,
        "observed_activation_head": "CRAT-" + "3" * 24,
        **overrides,
    }
    return ShadowActivationAuthorizationBinding.model_validate(payload)


def _action(**overrides) -> ShadowActivationAuthorizationAction:
    payload = {
        "sequence_index": 0,
        "previous_action_id": None,
        "governance_policy": _policy(),
        "binding": _binding(),
        "readiness_status": "SHADOW_ACTIVATION_READY_CANDIDATE",
        "operator_action": _operator_action(
            ShadowActivationAuthorizationActionType.INITIATE
        ),
        "reason_codes": ["P9R_INITIATE"],
        "missing_inputs": [],
        "network_calls": 0,
        "shadow_activation_authorized": False,
        **{key: False for key in SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS},
        **overrides,
    }
    fingerprint = shadow_activation_authorization_action_fingerprint(payload)
    return ShadowActivationAuthorizationAction(
        action_id="SHAA-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=NOW,
        **payload,
    )


def _evidence(**overrides) -> ShadowActivationAuthorizationEvidence:
    payload = {
        "status": ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED.value,
        "lifecycle": ShadowActivationAuthorizationLifecycle.AUTHORIZED.value,
        "evaluated_at": CONFIRM_AT,
        "governance_mode": (
            ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP.value
        ),
        "proposed_action": PROPOSED_ACTION.value,
        "proposed_from_state": REQUIRED_ACTIVATION_STATE.value,
        "proposed_to_state": PROPOSED_TO_STATE.value,
        "proposed_output_mode": PROPOSED_OUTPUT_MODE.value,
        "designated_operator_principal_id": OPERATOR,
        "readiness_id": "SARE-" + "a" * 24,
        "readiness_fingerprint": "b" * 64,
        "readiness_status": "SHADOW_ACTIVATION_READY_CANDIDATE",
        "arm_dry_run_apply_id": "ADTE-" + "c" * 24,
        "arm_dry_run_apply_fingerprint": "d" * 64,
        "new_rollout_start_authorization_id": "NSAE-" + "e" * 24,
        "new_rollout_readiness_id": "NRRE-" + "f" * 24,
        "confirm_transition_id": "CRAT-" + "1" * 24,
        "reset_transition_id": "CRAT-" + "2" * 24,
        "arm_dry_run_transition_id": "CRAT-" + "3" * 24,
        "adoption_id": "FSA-" + "4" * 24,
        "source_gate_id": "CRRG-" + "5" * 24,
        "source_gate_fingerprint": "6" * 64,
        "policy_fingerprint": "7" * 64,
        "observed_activation_state": REQUIRED_ACTIVATION_STATE.value,
        "observed_output_mode": REQUIRED_OUTPUT_MODE.value,
        "observed_activation_head": "CRAT-" + "3" * 24,
        "required_operator_count": 1,
        "required_confirmation_count": 2,
        "completed_confirmation_count": 2,
        "initiated_by_principal_id": OPERATOR,
        "confirmed_by_principal_id": OPERATOR,
        "initiated_at": NOW,
        "earliest_confirm_at": COOLDOWN_AT,
        "confirmed_at": CONFIRM_AT,
        "expires_at": EXPIRES_AT,
        "rejected_by_principal_id": None,
        "withdrawn_by_principal_id": None,
        "cooldown_satisfied": True,
        "authorization_within_ttl": True,
        "same_principal_verified": True,
        "readiness_verified": True,
        "activation_binding_verified": True,
        "source_gate_verified": True,
        "lineage_verified": True,
        "shadow_activation_authorized": True,
        "reason_codes": ["P9R_SHADOW_ACTIVATION_AUTHORIZED"],
        "missing_inputs": [],
        "network_calls": 0,
        **{key: False for key in SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS},
        **overrides,
    }
    fingerprint = shadow_activation_authorization_fingerprint(payload)
    return ShadowActivationAuthorizationEvidence(
        authorization_id="SHAE-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=CONFIRM_AT,
        **payload,
    )


def test_default_policy_is_single_operator_two_step():
    policy = _policy()
    assert (
        policy.governance_mode
        is ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    )
    assert policy.designated_operator_principal_id == OPERATOR
    assert policy.minimum_confirmation_delay_seconds == 600
    assert policy.authorization_ttl_seconds == 86400
    assert policy.required_operator_count == 1
    assert policy.required_confirmation_count == 2


def test_policy_rejects_blank_principal():
    with pytest.raises(ValidationError):
        _policy(designated_operator_principal_id="   ")


def test_policy_rejects_ttl_not_exceeding_cooldown():
    with pytest.raises(ValidationError):
        _policy(minimum_confirmation_delay_seconds=600, authorization_ttl_seconds=600)


def test_policy_rejects_fake_dual_control():
    """Two operators / three confirmations are not representable."""
    with pytest.raises(ValidationError):
        _policy(required_operator_count=2)
    with pytest.raises(ValidationError):
        _policy(required_confirmation_count=3)


def test_operator_action_requires_aware_timestamp():
    with pytest.raises(ValidationError):
        _operator_action(
            ShadowActivationAuthorizationActionType.INITIATE,
            recorded_at=datetime(2026, 7, 9, 3, 0),
        )


def test_operator_action_fingerprint_tamper_is_rejected():
    action = _operator_action(ShadowActivationAuthorizationActionType.INITIATE)
    with pytest.raises(ValidationError):
        ShadowActivationAuthorizationOperatorAction.model_validate(
            {**action.model_dump(mode="python"), "operator_principal_id": "someone-else"}
        )


def test_binding_requires_the_linked_arm_dry_run_head():
    with pytest.raises(ValidationError):
        _binding(observed_activation_head="CRAT-" + "9" * 24)


def test_binding_requires_dry_run_armed_dry_run():
    from backend.portfolio.factor_candidate_ranking_activation_models import (
        RankingRolloutActivationState,
        RankingRolloutOutputMode,
    )

    with pytest.raises(ValidationError):
        _binding(observed_activation_state=RankingRolloutActivationState.SHADOW_ACTIVE)
    with pytest.raises(ValidationError):
        _binding(observed_output_mode=RankingRolloutOutputMode.DUAL_WRITE_SHADOW)


def test_action_identifier_and_schema():
    action = _action()
    assert action.action_id.startswith("SHAA-")
    assert action.schema_version == SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION
    assert action.shadow_activation_authorized is False
    assert action.network_calls == 0


def test_journal_must_open_with_initiate():
    with pytest.raises(ValidationError):
        _action(
            operator_action=_operator_action(
                ShadowActivationAuthorizationActionType.CONFIRM
            )
        )


def test_action_rejects_a_foreign_principal():
    with pytest.raises(ValidationError):
        _action(
            operator_action=_operator_action(
                ShadowActivationAuthorizationActionType.INITIATE,
                principal="op-someone-else",
            )
        )


def test_action_rejects_a_tampered_identifier():
    action = _action()
    with pytest.raises(ValidationError):
        ShadowActivationAuthorizationAction.model_validate(
            {**action.model_dump(mode="python"), "action_id": "SHAA-" + "9" * 24}
        )


def test_action_never_carries_an_authorization_grant():
    action = _action()
    with pytest.raises(ValidationError):
        ShadowActivationAuthorizationAction.model_validate(
            {**action.model_dump(mode="python"), "shadow_activation_authorized": True}
        )


@pytest.mark.parametrize("flag", SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS)
def test_action_rejects_any_true_execution_flag(flag):
    action = _action()
    with pytest.raises(ValidationError):
        ShadowActivationAuthorizationAction.model_validate(
            {**action.model_dump(mode="python"), flag: True}
        )


def test_cooldown_and_ttl_helpers_are_inclusive_boundaries():
    assert earliest_confirm_at(NOW, 600) == COOLDOWN_AT
    assert authorization_expires_at(NOW, 86400) == EXPIRES_AT


def test_authorized_evidence_shape():
    evidence = _evidence()
    assert evidence.authorization_id.startswith("SHAE-")
    assert (
        evidence.status
        is ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
    )
    assert evidence.shadow_activation_authorized is True
    assert evidence.completed_confirmation_count == 2
    assert evidence.initiated_by_principal_id == evidence.confirmed_by_principal_id
    assert evidence.proposed_action is PROPOSED_ACTION
    assert evidence.proposed_to_state is PROPOSED_TO_STATE
    assert evidence.proposed_output_mode is PROPOSED_OUTPUT_MODE
    assert evidence.network_calls == 0


def test_authorized_status_requires_the_flag_to_match():
    with pytest.raises(ValidationError):
        _evidence(shadow_activation_authorized=False)


def test_authorized_status_requires_two_confirmations():
    with pytest.raises(ValidationError):
        _evidence(completed_confirmation_count=1, confirmed_at=None,
                  confirmed_by_principal_id=None)


def test_authorized_status_requires_the_same_principal():
    with pytest.raises(ValidationError):
        _evidence(confirmed_by_principal_id="op-someone-else")


def test_authorized_status_requires_initiate_before_confirm():
    with pytest.raises(ValidationError):
        _evidence(confirmed_at=NOW)


def test_authorized_status_requires_the_cooldown_to_elapse():
    with pytest.raises(ValidationError):
        _evidence(confirmed_at=NOW + timedelta(seconds=60), cooldown_satisfied=False)


def test_authorized_status_requires_confirmation_within_ttl():
    with pytest.raises(ValidationError):
        _evidence(
            confirmed_at=EXPIRES_AT + timedelta(seconds=1),
            authorization_within_ttl=False,
        )


def test_authorized_status_cannot_carry_a_withdrawal():
    with pytest.raises(ValidationError):
        _evidence(withdrawn_by_principal_id=OPERATOR)


def test_authorized_status_requires_every_check_verified():
    with pytest.raises(ValidationError):
        _evidence(source_gate_verified=False)


@pytest.mark.parametrize("flag", SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS)
def test_evidence_rejects_any_true_execution_flag(flag):
    evidence = _evidence()
    with pytest.raises(ValidationError):
        ShadowActivationAuthorizationEvidence.model_validate(
            {**evidence.model_dump(mode="python"), flag: True}
        )


def test_pending_evidence_has_no_timeline_and_no_grant():
    evidence = _evidence(
        status=ShadowActivationAuthorizationStatus.AUTHORIZATION_PENDING.value,
        lifecycle=ShadowActivationAuthorizationLifecycle.PENDING.value,
        completed_confirmation_count=0,
        initiated_by_principal_id=None,
        confirmed_by_principal_id=None,
        initiated_at=None,
        earliest_confirm_at=None,
        confirmed_at=None,
        expires_at=None,
        shadow_activation_authorized=False,
        reason_codes=["P9R_AWAITING_INITIATE"],
    )
    assert evidence.shadow_activation_authorized is False
    assert evidence.completed_confirmation_count == 0
