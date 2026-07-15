from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_ranking_activation_models import (
    single_operator_two_step_proof_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_contracts import (
    ShadowActivationTransitionPersistenceContractError,
    assert_authorization_lineage_valid,
    assert_governance_proof_valid,
    reconstruct_governance_proof,
)
from backend.tests.p9t_fixtures import (
    DESIGNATED_OPERATOR,
    P9T_NOW,
    applied_context_p9t,
    get_p9t,
    record_p9t,
)


pytestmark = pytest.mark.asyncio


async def test_shaa_initiate_confirm_replay_succeeds(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        assert_authorization_lineage_valid(ctx.evidence, ctx.authorization_lineage)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    actions = stored.authorization_lineage
    assert [item.operator_action.action.value for item in actions] == [
        "INITIATE",
        "CONFIRM",
    ]
    initiate, confirm = actions
    assert initiate.action_id != confirm.action_id
    assert initiate.output_fingerprint != confirm.output_fingerprint
    assert (
        initiate.operator_action.recorded_at < confirm.operator_action.recorded_at
    )
    assert (
        initiate.operator_action.operator_principal_id
        == confirm.operator_action.operator_principal_id
        == DESIGNATED_OPERATOR
    )


async def test_governance_proof_reconstructs_from_stored_rows(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    proof = stored.governance_proof
    rebuilt = reconstruct_governance_proof(
        stored.evidence, stored.authorization_lineage
    )

    assert rebuilt.proof_fingerprint == proof.proof_fingerprint
    assert rebuilt.proof_fingerprint == stored.evidence.governance_proof_fingerprint
    # The same proof is embedded in the applied P8U CRAT.
    applied = stored.transition_lineage[-1]
    assert applied.governance_proof.proof_fingerprint == proof.proof_fingerprint
    assert proof.governance_mode == "SINGLE_OPERATOR_TWO_STEP"
    assert proof.designated_operator_principal_id == DESIGNATED_OPERATOR


async def test_proof_model_cannot_express_a_co_operator(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    fields = set(type(stored.governance_proof).model_fields)
    assert not any("co_operator" in name for name in fields)
    assert not any("second" in name for name in fields)
    assert stored.transition_lineage[-1].co_operator_action is None


async def test_proof_tampering_is_detected(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    forged = stored.governance_proof.model_copy(
        update={"designated_operator_principal_id": "op-someone-else"}
    )
    assert (
        single_operator_two_step_proof_fingerprint(forged)
        != forged.proof_fingerprint
    )
    with pytest.raises(ShadowActivationTransitionPersistenceContractError):
        assert_governance_proof_valid(
            stored.evidence, forged, stored.transition_lineage
        )


async def test_proof_must_bind_to_the_sate(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    drifted_evidence = stored.evidence.model_copy(
        update={"governance_proof_fingerprint": "0" * 64}
    )
    with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
        assert_governance_proof_valid(
            drifted_evidence, stored.governance_proof, stored.transition_lineage
        )

    assert "P9T_PROOF_SATE_BINDING_MISMATCH" in str(excinfo.value)


async def test_shaa_chain_break_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        broken = list(ctx.authorization_lineage)
        broken[1] = broken[1].model_copy(
            update={"previous_action_id": "SHAA-" + "9" * 24}
        )

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_authorization_lineage_valid(ctx.evidence, broken)

    assert "P9T_AUTHORIZATION_CHAIN_BROKEN" in str(excinfo.value)


async def test_shaa_sequence_gap_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        gapped = [ctx.authorization_lineage[0]] + [
            ctx.authorization_lineage[1].model_copy(update={"sequence_index": 5})
        ]

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_authorization_lineage_valid(ctx.evidence, gapped)

    assert "P9T_AUTHORIZATION_SEQUENCE_GAP" in str(excinfo.value)


async def test_shaa_must_open_with_initiate(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        confirm_first = [ctx.authorization_lineage[1].model_copy(
            update={"sequence_index": 0, "previous_action_id": None}
        )]

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_authorization_lineage_valid(ctx.evidence, confirm_first)

    assert "P9T_AUTHORIZATION_MUST_OPEN_WITH_INITIATE" in str(excinfo.value)


async def test_shaa_action_fingerprint_tamper_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        forged = list(ctx.authorization_lineage)
        forged[0] = forged[0].model_copy(update={"output_fingerprint": "0" * 64})

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_authorization_lineage_valid(ctx.evidence, forged)

    assert "P9T_AUTHORIZATION_FINGERPRINT_MISMATCH" in str(excinfo.value)


async def test_snapshot_mismatch_against_the_sate_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        drifted = ctx.evidence.model_copy(
            update={"initiate_action_fingerprint": "0" * 64}
        )

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_authorization_lineage_valid(drifted, ctx.authorization_lineage)

    assert "P9T_AUTHORIZATION_SNAPSHOT_MISMATCH" in str(excinfo.value)


async def test_display_name_change_does_not_create_a_second_principal(
    p9t_database, tmp_path
):
    """Identity is the principal id; a display name is audit metadata."""
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    principals = {
        item.operator_action.operator_principal_id
        for item in stored.authorization_lineage
    }
    display_names = {
        item.operator_action.operator_display_name
        for item in stored.authorization_lineage
    }
    assert principals == {DESIGNATED_OPERATOR}
    assert len(display_names) == 1
    assert stored.evidence.apply_operator_principal_id == DESIGNATED_OPERATOR
    assert (
        stored.transition_lineage[-1].operator_action.operator_principal_id
        == DESIGNATED_OPERATOR
    )
