from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_rollback_transition_applier import (
    apply_request_rollback_transition,
)
from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    _FALSE_ONLY_FIELDS,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    RollbackTransitionApplyEvidence,
    RollbackTransitionApplyResult,
    RollbackTransitionApplyStatus,
)
from backend.tests.p9a_fixtures import P9A_NOW, authorized_context


def _applied(tmp_path):
    ctx = authorized_context(tmp_path)
    return apply_request_rollback_transition(
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name="alice",
        reason="authorized rollback request",
        now=P9A_NOW,
    )


def test_p8u_action_pins_match_the_activation_enum():
    assert APPLIED_ACTION == "REQUEST_ROLLBACK"
    assert APPLIED_FROM_STATE == "SHADOW_ACTIVE"
    assert APPLIED_TO_STATE == "ROLLBACK_REQUESTED"


def test_transition_applied_is_not_a_false_only_field():
    """P9A is the one phase allowed to set transition_applied true."""
    assert "transition_applied" not in _FALSE_ONLY_FIELDS
    assert "rollback_executed" in _FALSE_ONLY_FIELDS
    assert "rollback_execution_allowed" in _FALSE_ONLY_FIELDS
    assert "candidate_selection_replacement_allowed" in _FALSE_ONLY_FIELDS


def test_apply_identifier_and_fingerprint(tmp_path):
    evidence = _applied(tmp_path).evidence
    assert evidence.apply_id.startswith("RTAE-")
    assert len(evidence.apply_id) == 29
    assert len(evidence.output_fingerprint) == 64


def test_apply_evidence_tamper_rejected(tmp_path):
    evidence = _applied(tmp_path).evidence
    data = evidence.model_dump(mode="python")
    data["applier_operator_name"] = "mallory"
    with pytest.raises(ValueError):
        RollbackTransitionApplyEvidence.model_validate(data)


def test_applied_status_requires_transition_id(tmp_path):
    evidence = _applied(tmp_path).evidence
    data = evidence.model_dump(mode="python")
    data["applied_transition_id"] = None
    with pytest.raises(ValueError):
        RollbackTransitionApplyEvidence.model_validate(data)


def test_applied_status_requires_transition_applied_true(tmp_path):
    evidence = _applied(tmp_path).evidence
    data = evidence.model_dump(mode="python")
    data["transition_applied"] = False
    with pytest.raises(ValueError):
        RollbackTransitionApplyEvidence.model_validate(data)


def test_applied_status_requires_applier_to_be_an_approver(tmp_path):
    evidence = _applied(tmp_path).evidence
    data = evidence.model_dump(mode="python")
    data["approver_names"] = ["bob", "carol"]
    with pytest.raises(ValueError):
        RollbackTransitionApplyEvidence.model_validate(data)


def test_blocked_status_must_not_carry_a_transition(tmp_path):
    evidence = _applied(tmp_path).evidence
    data = evidence.model_dump(mode="python")
    data["status"] = RollbackTransitionApplyStatus.APPLY_BLOCKED.value
    data["transition_applied"] = False
    with pytest.raises(ValueError):
        RollbackTransitionApplyEvidence.model_validate(data)


def test_result_requires_transition_to_match_evidence(tmp_path):
    result = _applied(tmp_path)
    with pytest.raises(ValueError):
        RollbackTransitionApplyResult(evidence=result.evidence, transition=None)


def test_result_roundtrip(tmp_path):
    result = _applied(tmp_path)
    assert result.transition is not None
    assert result.evidence.applied_transition_id == result.transition.transition_id
