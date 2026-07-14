from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    apply_activate_shadow_transition,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ACTIVATE_SHADOW_APPLIED_FACT_KEYS,
    ACTIVATE_SHADOW_FALSE_FLAG_KEYS,
    ACTIVATE_SHADOW_TRANSITION_APPLY_SCHEMA_VERSION,
    PRODUCTION_GOVERNANCE_MODE,
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
    activate_shadow_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationGovernanceMode,
    SingleOperatorTwoStepActivationProof,
    single_operator_two_step_proof_fingerprint,
)
from backend.tests.p9s_fixtures import (
    APPLY_REASON,
    DESIGNATED_OPERATOR,
    P9S_NOW,
    authorized_context_p9s,
)


pytestmark = pytest.mark.asyncio

KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 7, 9, 3, 0, tzinfo=KST)


def _proof(**overrides) -> SingleOperatorTwoStepActivationProof:
    payload = {
        "authorization_id": "SHAE-" + "a" * 24,
        "authorization_fingerprint": "b" * 64,
        "designated_operator_principal_id": "op-owner",
        "initiate_action_id": "SHAA-" + "1" * 24,
        "initiate_action_fingerprint": "c" * 64,
        "confirm_action_id": "SHAA-" + "2" * 24,
        "confirm_action_fingerprint": "d" * 64,
        "initiated_at": NOW,
        "earliest_confirm_at": NOW + timedelta(seconds=600),
        "confirmed_at": NOW + timedelta(minutes=30),
        "expires_at": NOW + timedelta(seconds=86400),
        "readiness_id": "SARE-" + "e" * 24,
        "readiness_fingerprint": "f" * 64,
        "observed_activation_head": "CRAT-" + "3" * 24,
        "adoption_id": "FSA-" + "4" * 24,
        "source_gate_id": "CRRG-" + "5" * 24,
        "source_gate_fingerprint": "6" * 64,
        "policy_fingerprint": "7" * 64,
        **overrides,
    }
    return SingleOperatorTwoStepActivationProof(
        **payload,
        proof_fingerprint=single_operator_two_step_proof_fingerprint(payload),
    )


async def _applied(session, tmp_path):
    ctx = await authorized_context_p9s(session, tmp_path)
    result = await apply_activate_shadow_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        source_gate=ctx.source_gate,
        apply_operator_principal_id=DESIGNATED_OPERATOR,
        reason=APPLY_REASON,
        now=P9S_NOW,
    )
    return result.evidence


async def test_proof_has_no_co_operator_field():
    """The shape itself cannot express a second person."""
    fields = set(SingleOperatorTwoStepActivationProof.model_fields)
    assert not any("co_operator" in name for name in fields)
    assert not any("second" in name for name in fields)
    assert "designated_operator_principal_id" in fields


async def test_proof_governance_mode_is_pinned():
    proof = _proof()
    assert proof.governance_mode == "SINGLE_OPERATOR_TWO_STEP"
    with pytest.raises(ValidationError):
        SingleOperatorTwoStepActivationProof.model_validate(
            {**proof.model_dump(mode="python"), "governance_mode": "DUAL_OPERATOR_LEGACY"}
        )


async def test_proof_requires_distinct_actions():
    with pytest.raises(ValidationError):
        _proof(initiate_action_id="SHAA-" + "1" * 24, confirm_action_id="SHAA-" + "1" * 24)
    with pytest.raises(ValidationError):
        _proof(initiate_action_fingerprint="c" * 64, confirm_action_fingerprint="c" * 64)


async def test_proof_requires_initiate_before_confirm():
    with pytest.raises(ValidationError):
        _proof(confirmed_at=NOW - timedelta(minutes=1))


async def test_proof_requires_the_cooldown_and_ttl():
    with pytest.raises(ValidationError):
        _proof(confirmed_at=NOW + timedelta(seconds=1))  # before earliest_confirm_at
    with pytest.raises(ValidationError):
        _proof(confirmed_at=NOW + timedelta(seconds=86401))  # past expires_at


async def test_proof_requires_a_non_blank_principal():
    with pytest.raises(ValidationError):
        _proof(designated_operator_principal_id="   ")


async def test_proof_tampering_invalidates_the_fingerprint():
    proof = _proof()
    for field, value in (
        ("designated_operator_principal_id", "op-someone-else"),
        ("confirm_action_id", "SHAA-" + "9" * 24),
        ("readiness_fingerprint", "0" * 64),
    ):
        with pytest.raises(ValidationError):
            SingleOperatorTwoStepActivationProof.model_validate(
                {**proof.model_dump(mode="python"), field: value}
            )


async def test_applied_evidence_shape(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    assert evidence.apply_id.startswith("SATE-")
    assert evidence.schema_version == ACTIVATE_SHADOW_TRANSITION_APPLY_SCHEMA_VERSION
    assert evidence.status is (
        ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
    )
    assert evidence.governance_mode is PRODUCTION_GOVERNANCE_MODE
    assert evidence.governance_mode is (
        RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    )
    assert evidence.required_real_operator_count == 1
    assert evidence.required_authorization_action_count == 2
    assert evidence.co_operator_required is False
    assert all(getattr(evidence, key) for key in ACTIVATE_SHADOW_APPLIED_FACT_KEYS)
    assert evidence.network_calls == 0
    assert (
        activate_shadow_transition_apply_fingerprint(evidence)
        == evidence.output_fingerprint
    )


async def test_evidence_rejects_a_second_operator_requirement(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    with pytest.raises(ValidationError):
        ShadowActivationTransitionApplyEvidence.model_validate(
            {**evidence.model_dump(mode="python"), "co_operator_required": True}
        )


async def test_evidence_rejects_a_mismatched_apply_principal(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    with pytest.raises(ValidationError):
        ShadowActivationTransitionApplyEvidence.model_validate(
            {
                **evidence.model_dump(mode="python"),
                "apply_operator_principal_id": "op-someone-else",
            }
        )


async def test_applied_evidence_requires_two_distinct_actions(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    with pytest.raises(ValidationError):
        ShadowActivationTransitionApplyEvidence.model_validate(
            {
                **evidence.model_dump(mode="python"),
                "confirm_action_id": evidence.initiate_action_id,
            }
        )


@pytest.mark.parametrize("flag", ACTIVATE_SHADOW_FALSE_FLAG_KEYS)
async def test_evidence_rejects_any_true_execution_flag(p9q_database, tmp_path, flag):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    with pytest.raises(ValidationError):
        ShadowActivationTransitionApplyEvidence.model_validate(
            {**evidence.model_dump(mode="python"), flag: True}
        )


@pytest.mark.parametrize("fact", ACTIVATE_SHADOW_APPLIED_FACT_KEYS)
async def test_applied_status_requires_every_apply_fact(p9q_database, tmp_path, fact):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    with pytest.raises(ValidationError):
        ShadowActivationTransitionApplyEvidence.model_validate(
            {**evidence.model_dump(mode="python"), fact: False}
        )


async def test_evidence_is_deterministic(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        evidence = await _applied(session, tmp_path)

    revived = ShadowActivationTransitionApplyEvidence.model_validate(
        evidence.model_dump(mode="python")
    )
    assert revived.output_fingerprint == evidence.output_fingerprint
    assert revived.apply_id == evidence.apply_id
