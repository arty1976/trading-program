from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    apply_activate_shadow_transition,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_contracts import (
    ShadowActivationTransitionContractError,
    activate_shadow_authorization_from_document,
    assert_activate_shadow_payload_safe,
    assert_activate_shadow_transition_apply_safe,
    assert_shadow_activation_applied,
    assert_single_operator_activate_shadow_transition,
    assert_single_operator_two_step_proof_safe,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ACTIVATE_SHADOW_FALSE_FLAG_KEYS,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    single_operator_two_step_proof_fingerprint,
)
from backend.tests.p9s_fixtures import (
    APPLY_REASON,
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9S_NOW,
    authorization_document,
    authorized_context_p9s,
    withdrawn_context_p9s,
)


pytestmark = pytest.mark.asyncio


async def _apply(session, ctx, *, principal=DESIGNATED_OPERATOR):
    return await apply_activate_shadow_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        source_gate=ctx.source_gate,
        apply_operator_principal_id=principal,
        reason=APPLY_REASON,
        now=P9S_NOW,
    )


async def test_applied_evidence_and_transition_pass_the_contracts(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)

    assert_activate_shadow_transition_apply_safe(result.evidence)
    assert_shadow_activation_applied(result.evidence)
    assert_single_operator_activate_shadow_transition(result.transition)
    assert_single_operator_two_step_proof_safe(result.transition.governance_proof)


async def test_blocked_evidence_is_not_applied(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx, principal=OTHER_OPERATOR)

    assert_activate_shadow_transition_apply_safe(result.evidence)
    with pytest.raises(ShadowActivationTransitionContractError) as excinfo:
        assert_shadow_activation_applied(result.evidence)
    assert "P9S_NOT_APPLIED" in str(excinfo.value)


async def test_evidence_fingerprint_tamper_is_rejected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        forged = result.evidence.model_copy(update={"output_fingerprint": "0" * 64})

    with pytest.raises(ShadowActivationTransitionContractError):
        assert_activate_shadow_transition_apply_safe(forged)


@pytest.mark.parametrize("flag", ACTIVATE_SHADOW_FALSE_FLAG_KEYS)
async def test_no_submit_violation_is_rejected(p9q_database, tmp_path, flag):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        forged = result.evidence.model_copy(update={flag: True})

    with pytest.raises(ShadowActivationTransitionContractError):
        assert_activate_shadow_transition_apply_safe(forged)


async def test_transition_carrying_a_co_operator_is_rejected(p9q_database, tmp_path):
    from backend.portfolio.factor_candidate_ranking_activation_machine import (
        make_ranking_activation_operator_action,
    )
    from backend.portfolio.factor_candidate_ranking_activation_models import (
        RankingActivationAction,
    )

    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        co = make_ranking_activation_operator_action(
            RankingActivationAction.ACTIVATE_SHADOW,
            operator_name="risk-op",
            reason="co-sign",
            approved_at=P9S_NOW,
        )
        forged = result.transition.model_copy(update={"co_operator_action": co})

    with pytest.raises(ShadowActivationTransitionContractError) as excinfo:
        assert_single_operator_activate_shadow_transition(forged)
    assert "P9S_CO_OPERATOR_FORBIDDEN" in str(excinfo.value)


async def test_transition_without_a_proof_is_rejected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        forged = result.transition.model_copy(update={"governance_proof": None})

    with pytest.raises(ShadowActivationTransitionContractError) as excinfo:
        assert_single_operator_activate_shadow_transition(forged)
    assert "P9S_GOVERNANCE_PROOF_MISSING" in str(excinfo.value)


async def test_governance_proof_tampering_is_detected(p9q_database, tmp_path):
    """Swapping the principal invalidates the proof fingerprint, so it fails closed."""
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        genuine = result.transition.governance_proof
        forged_proof = genuine.model_copy(
            update={"designated_operator_principal_id": "op-someone-else"}
        )

    assert forged_proof.proof_fingerprint == genuine.proof_fingerprint
    assert (
        single_operator_two_step_proof_fingerprint(forged_proof)
        != forged_proof.proof_fingerprint
    )
    with pytest.raises(ShadowActivationTransitionContractError) as excinfo:
        assert_single_operator_two_step_proof_safe(forged_proof)
    assert str(excinfo.value) in (
        "P9S_PROOF_UNSAFE",
        "P9S_PROOF_FINGERPRINT_MISMATCH",
    )


async def test_authorized_document_is_accepted(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        document = authorization_document(ctx)

    parsed = activate_shadow_authorization_from_document(document)
    assert parsed.authorization_id == ctx.authorization.authorization_id
    assert parsed.shadow_activation_authorized is True


async def test_withdrawn_authorization_document_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await withdrawn_context_p9s(session, tmp_path)
        # The SHAE snapshot was authorized, but the current derived status is not.
        current = ctx.evaluate_authorization(now=P9S_NOW)
        document = {"shadow_activation_authorization": current.model_dump(mode="json")}

    with pytest.raises(ShadowActivationTransitionContractError) as excinfo:
        activate_shadow_authorization_from_document(document)
    assert "P9S_NOT_AUTHORIZED" in str(excinfo.value)


async def test_nested_unsafe_permission_is_rejected_recursively():
    payload = {"apply": {"nested": [{"deep": {"adopted_ranking_authoritative": True}}]}}
    with pytest.raises(ShadowActivationTransitionContractError):
        assert_activate_shadow_payload_safe(payload)


async def test_nested_secret_is_rejected():
    payload = {"apply": {"nested": {"app_secret": "abcd1234"}}}
    with pytest.raises(ShadowActivationTransitionContractError):
        assert_activate_shadow_payload_safe(payload)


async def test_clean_payload_passes():
    assert_activate_shadow_payload_safe(
        {
            "apply": {
                "status": "SHADOW_ACTIVATION_APPLIED",
                "adopted_ranking_authoritative": False,
                "ranking_replacement_allowed": False,
            }
        }
    )
