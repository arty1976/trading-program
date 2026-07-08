from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_confirm_transition_applier import (
    apply_confirm_rollback_transition,
)
from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    _FALSE_ONLY_FIELDS,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    ConfirmTransitionApplyEvidence,
    ConfirmTransitionApplyResult,
    ConfirmTransitionApplyStatus,
)
from backend.tests.p9d_fixtures import P9D_NOW, authorized_confirm_context


pytestmark = pytest.mark.asyncio


async def _applied(session, tmp_path):
    ctx = await authorized_confirm_context(session, tmp_path)
    return await apply_confirm_rollback_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name="alice",
        reason="confirm the rollback",
        now=P9D_NOW,
    )


async def test_p8u_action_pins_match_the_activation_enum():
    assert APPLIED_ACTION == "CONFIRM_ROLLBACK"
    assert APPLIED_FROM_STATE == "ROLLBACK_REQUESTED"
    assert APPLIED_TO_STATE == "ROLLED_BACK"


async def test_transition_applied_is_not_a_false_only_field():
    """P9D is allowed to set transition_applied true; rollback_executed never."""
    assert "transition_applied" not in _FALSE_ONLY_FIELDS
    assert "rollback_executed" in _FALSE_ONLY_FIELDS
    assert "rollback_execution_allowed" in _FALSE_ONLY_FIELDS
    assert "candidate_selection_replacement_allowed" in _FALSE_ONLY_FIELDS


async def test_apply_identifier_and_fingerprint(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    assert evidence.apply_id.startswith("CTAE-")
    assert len(evidence.apply_id) == 29
    assert len(evidence.output_fingerprint) == 64


async def test_apply_evidence_tamper_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    data = evidence.model_dump(mode="python")
    data["applier_operator_name"] = "mallory"
    with pytest.raises(ValueError):
        ConfirmTransitionApplyEvidence.model_validate(data)


async def test_applied_status_requires_transition_id(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    data = evidence.model_dump(mode="python")
    data["applied_transition_id"] = None
    with pytest.raises(ValueError):
        ConfirmTransitionApplyEvidence.model_validate(data)


async def test_applied_status_requires_every_precondition(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    for field in (
        "activation_binding_verified",
        "authorization_still_authorized",
        "authorization_within_ttl",
        "confirm_candidate_still_valid",
    ):
        data = evidence.model_dump(mode="python")
        data[field] = False
        with pytest.raises(ValueError):
            ConfirmTransitionApplyEvidence.model_validate(data)


async def test_applied_status_requires_rolled_back_result(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    data = evidence.model_dump(mode="python")
    data["resulting_output_mode"] = "LEGACY_ONLY"
    with pytest.raises(ValueError):
        ConfirmTransitionApplyEvidence.model_validate(data)


async def test_applied_status_requires_applier_to_be_an_approver(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    data = evidence.model_dump(mode="python")
    data["approver_names"] = ["bob", "carol"]
    with pytest.raises(ValueError):
        ConfirmTransitionApplyEvidence.model_validate(data)


async def test_blocked_status_must_not_carry_a_transition(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        evidence = (await _applied(session, tmp_path)).evidence
    data = evidence.model_dump(mode="python")
    data["status"] = ConfirmTransitionApplyStatus.CONFIRM_APPLY_BLOCKED.value
    data["transition_applied"] = False
    with pytest.raises(ValueError):
        ConfirmTransitionApplyEvidence.model_validate(data)


async def test_result_requires_transition_to_match_evidence(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        result = await _applied(session, tmp_path)
    with pytest.raises(ValueError):
        ConfirmTransitionApplyResult(evidence=result.evidence, transition=None)


async def test_result_roundtrip(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        result = await _applied(session, tmp_path)
    assert result.transition is not None
    assert result.evidence.applied_transition_id == result.transition.transition_id
