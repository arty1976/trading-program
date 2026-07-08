from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    build_rollback_authorization_action,
    evaluate_request_rollback_authorization,
    make_rollback_authorization_operator_action,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    RollbackAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    REQUIRED_APPROVAL_COUNT,
    RequestRollbackAuthorizationEvidence,
    RollbackAuthorizationAction,
    RollbackAuthorizationActionEvidence,
    RollbackAuthorizationLifecycle,
    RollbackAuthorizationStatus,
    approval_expires_at,
)
from backend.tests.p8z_fixtures import (
    P8Z_NOW,
    matching_activation_state,
    rollback_candidate,
)


def _empty_state() -> RollbackAuthorizationJournalState:
    return RollbackAuthorizationJournalState(
        lifecycle=RollbackAuthorizationLifecycle.PENDING, action_count=0
    )


def test_p8u_action_pins_match_the_activation_enum():
    assert AUTHORIZED_ACTION == "REQUEST_ROLLBACK"
    assert AUTHORIZED_FROM_STATE == "SHADOW_ACTIVE"
    assert AUTHORIZED_TO_STATE == "ROLLBACK_REQUESTED"
    assert REQUIRED_APPROVAL_COUNT == 2


def test_operator_action_fingerprint_roundtrip():
    action = make_rollback_authorization_operator_action(
        RollbackAuthorizationAction.APPROVE,
        operator_name="alice",
        reason="ok",
        recorded_at=P8Z_NOW,
    )
    assert len(action.action_fingerprint) == 64


def test_operator_action_tamper_rejected():
    action = make_rollback_authorization_operator_action(
        RollbackAuthorizationAction.APPROVE,
        operator_name="alice",
        reason="ok",
        recorded_at=P8Z_NOW,
    )
    data = action.model_dump(mode="python")
    data["operator_name"] = "mallory"
    with pytest.raises(ValueError):
        type(action).model_validate(data)


def test_action_evidence_identifier_and_pins():
    candidate = rollback_candidate()
    evidence = build_rollback_authorization_action(
        candidate,
        RollbackAuthorizationAction.APPROVE,
        now=P8Z_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=_empty_state(),
    )
    assert evidence.action_id.startswith("RBAA-")
    assert evidence.sequence_index == 0
    assert evidence.previous_action_id is None
    assert evidence.candidate_fingerprint == candidate.output_fingerprint
    assert evidence.rollback_execution_allowed is False
    assert evidence.transition_applied is False
    assert evidence.rollback_executed is False


def test_action_evidence_tamper_rejected():
    candidate = rollback_candidate()
    evidence = build_rollback_authorization_action(
        candidate,
        RollbackAuthorizationAction.APPROVE,
        now=P8Z_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=_empty_state(),
    )
    data = evidence.model_dump(mode="python")
    data["candidate_fingerprint"] = "f" * 64
    with pytest.raises(ValueError):
        RollbackAuthorizationActionEvidence.model_validate(data)


def test_authorization_evidence_identifier_and_pins():
    candidate = rollback_candidate()
    evidence = evaluate_request_rollback_authorization(
        candidate, _empty_state(), matching_activation_state(candidate), now=P8Z_NOW
    )
    assert evidence.authorization_id.startswith("RRAE-")
    assert evidence.status is RollbackAuthorizationStatus.AUTHORIZATION_PENDING
    assert evidence.authorized_action == "REQUEST_ROLLBACK"
    assert evidence.transition_applied is False
    assert evidence.rollback_executed is False
    assert evidence.rollback_execution_allowed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.candidate_selection_replacement_allowed is False
    assert evidence.network_calls == 0


def test_authorization_evidence_tamper_rejected():
    candidate = rollback_candidate()
    evidence = evaluate_request_rollback_authorization(
        candidate, _empty_state(), matching_activation_state(candidate), now=P8Z_NOW
    )
    data = evidence.model_dump(mode="python")
    data["approval_count"] = 2
    with pytest.raises(ValueError):
        RequestRollbackAuthorizationEvidence.model_validate(data)


def test_authorized_status_requires_verified_binding():
    """A hand-built AUTHORIZED evidence with a broken binding must not validate."""
    candidate = rollback_candidate()
    evidence = evaluate_request_rollback_authorization(
        candidate, _empty_state(), matching_activation_state(candidate), now=P8Z_NOW
    )
    data = evidence.model_dump(mode="python")
    data["status"] = RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED.value
    data["activation_binding_verified"] = False
    with pytest.raises(ValueError):
        RequestRollbackAuthorizationEvidence.model_validate(data)


def test_expires_at_is_first_approval_plus_ttl():
    first = P8Z_NOW
    assert approval_expires_at(first, DEFAULT_APPROVAL_TTL_HOURS) == first + timedelta(
        hours=24
    )
