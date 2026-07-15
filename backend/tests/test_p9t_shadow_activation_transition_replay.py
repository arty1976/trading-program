from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_contracts import (
    ShadowActivationTransitionPersistenceContractError,
    assert_transition_lineage_valid,
    evaluate_live_activation,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
)
from backend.tests.p9t_fixtures import (
    P9T_NOW,
    applied_context_p9t,
    extend_live_lineage,
    get_p9t,
    record_p9t,
)


pytestmark = pytest.mark.asyncio

CLOSED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED
BLOCKED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_BLOCKED

ROLLBACK_CHAIN = [
    RankingActivationAction.REQUEST_ROLLBACK,
    RankingActivationAction.CONFIRM_ROLLBACK,
    RankingActivationAction.RESET,
]


async def test_complete_lineage_replays_through_activate_shadow(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    lineage = stored.transition_lineage
    head, arm, reset, confirm = lineage[-1], lineage[-2], lineage[-3], lineage[-4]

    assert head.action is RankingActivationAction.ACTIVATE_SHADOW
    assert head.schema_version == "p8u.v2"
    assert head.transition_id == stored.evidence.applied_transition_id
    assert head.from_state.value == "DRY_RUN_ARMED"
    assert head.to_state.value == "SHADOW_ACTIVE"
    assert head.output_mode.value == "DUAL_WRITE_SHADOW"

    assert arm.action is RankingActivationAction.ARM_DRY_RUN
    assert arm.transition_id == stored.evidence.source_arm_dry_run_transition_id
    assert head.previous_transition_id == arm.transition_id
    assert reset.action is RankingActivationAction.RESET
    assert reset.transition_id == stored.evidence.source_reset_transition_id
    assert confirm.action is RankingActivationAction.CONFIRM_ROLLBACK
    assert reset.previous_transition_id == confirm.transition_id


async def test_historical_activate_shadow_in_an_older_cycle_does_not_block(
    p9t_database, tmp_path
):
    """The rolled-back cycle legitimately contains its own ACTIVATE_SHADOW."""
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    historical = [
        item
        for item in stored.transition_lineage
        if item.action is RankingActivationAction.ACTIVATE_SHADOW
    ]
    assert len(historical) == 2  # one from the old cycle, one from P9S
    assert historical[0].schema_version == "p8u.v1"
    assert historical[0].co_operator_action is not None
    assert historical[1].schema_version == "p8u.v2"
    assert historical[1].co_operator_action is None
    assert stored.evidence_status is CLOSED


async def test_sequence_gap_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        gapped = ctx.transition_lineage[:2] + ctx.transition_lineage[3:]

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_transition_lineage_valid(ctx.evidence, gapped)

    assert "P9T_TRANSITION_SEQUENCE_GAP" in str(excinfo.value)


async def test_broken_previous_link_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        lineage = list(ctx.transition_lineage)
        lineage[2] = lineage[2].model_copy(
            update={"previous_transition_id": "CRAT-" + "9" * 24}
        )

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_transition_lineage_valid(ctx.evidence, lineage)

    assert "P9T_TRANSITION_CHAIN_BROKEN" in str(excinfo.value)


async def test_transition_fingerprint_mismatch_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        lineage = list(ctx.transition_lineage)
        lineage[-1] = lineage[-1].model_copy(update={"output_fingerprint": "0" * 64})

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_transition_lineage_valid(ctx.evidence, lineage)

    assert "P9T_TRANSITION_FINGERPRINT_MISMATCH" in str(excinfo.value)


async def test_applied_crat_mismatch_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        truncated = ctx.transition_lineage[:-1]

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_transition_lineage_valid(ctx.evidence, truncated)

    assert "P9T_APPLIED_CRAT_MISMATCH" in str(excinfo.value)


@pytest.mark.parametrize(
    "field, value, code",
    [
        ("adoption_id", "FSA-" + "9" * 24, "P9T_ADOPTION_DRIFT"),
        ("source_gate_id", "CRRG-" + "9" * 24, "P9T_SOURCE_GATE_DRIFT"),
        ("policy_fingerprint", "9" * 64, "P9T_POLICY_DRIFT"),
    ],
)
async def test_binding_drift_fails_closed(p9t_database, tmp_path, field, value, code):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        drifted = ctx.evidence.model_copy(update={field: value})

        with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
            assert_transition_lineage_valid(drifted, ctx.transition_lineage)

    assert code in str(excinfo.value)


async def test_applied_crat_is_current_head_reports_shadow_active(
    p9t_database, tmp_path
):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx, live_lineage=ctx.transition_lineage)

    live = stored.live
    assert stored.evidence_status is CLOSED
    assert live.live_lineage_supplied is True
    assert live.current_activation_state.value == "SHADOW_ACTIVE"
    assert live.current_output_mode.value == "DUAL_WRITE_SHADOW"
    assert live.current_activation_head == ctx.transition.transition_id
    assert live.applied_transition_is_current_head is True
    assert live.shadow_currently_active is True
    assert live.live_lineage_descends_from_applied_transition is True
    assert live.live_fork_detected is False


@pytest.mark.parametrize(
    "descendants, expected_state",
    [
        ([RankingActivationAction.REQUEST_ROLLBACK], "ROLLBACK_REQUESTED"),
        (ROLLBACK_CHAIN[:2], "ROLLED_BACK"),
        (ROLLBACK_CHAIN, "DISABLED"),
        (ROLLBACK_CHAIN + [RankingActivationAction.ARM_DRY_RUN], "DRY_RUN_ARMED"),
    ],
)
async def test_legitimate_descendants_do_not_erase_the_historical_close(
    p9t_database, tmp_path, descendants, expected_state
):
    """A later valid transition extends the chain; the historical apply stays valid."""
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        live = extend_live_lineage(ctx, descendants)
        stored = await get_p9t(session, ctx, live_lineage=live)

    assert stored.evidence_status is CLOSED  # history is immutable
    assert stored.live.current_activation_state.value == expected_state
    assert stored.live.live_lineage_descends_from_applied_transition is True
    assert stored.live.applied_transition_is_current_head is False
    assert stored.live.shadow_currently_active is False  # but shadow is not live now
    assert stored.evidence.activate_shadow_applied is True


async def test_a_later_full_cycle_does_not_erase_the_historical_close(
    p9t_database, tmp_path
):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        live = extend_live_lineage(
            ctx,
            ROLLBACK_CHAIN
            + [
                RankingActivationAction.ARM_DRY_RUN,
                RankingActivationAction.ACTIVATE_SHADOW,
            ],
        )
        stored = await get_p9t(session, ctx, live_lineage=live)

    assert stored.evidence_status is CLOSED
    assert stored.live.shadow_currently_active is True
    assert stored.live.applied_transition_is_current_head is False
    assert stored.live.live_lineage_descends_from_applied_transition is True


async def test_live_fork_before_the_stored_transition_fails_closed(
    p9t_database, tmp_path
):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        forked = list(ctx.transition_lineage)
        forked[-2] = forked[-2].model_copy(update={"output_fingerprint": "0" * 64})
        stored = await get_p9t(session, ctx, live_lineage=forked)

    assert stored.evidence_status is BLOCKED
    assert stored.live.live_fork_detected is True
    assert stored.live.live_lineage_descends_from_applied_transition is False


async def test_live_missing_the_applied_transition_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        without_apply = ctx.transition_lineage[:-1]
        stored = await get_p9t(session, ctx, live_lineage=without_apply)

    assert stored.evidence_status is BLOCKED
    assert stored.live.live_fork_detected is True


async def test_no_live_lineage_leaves_current_state_unknown(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx, live_lineage=None)

    assert stored.evidence_status is CLOSED
    assert stored.live.live_lineage_supplied is False
    assert stored.live.current_activation_state is None
    assert stored.live.shadow_currently_active is False


async def test_evaluate_live_activation_is_pure(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    observation, consistent = evaluate_live_activation(
        ctx.evidence, ctx.transition_lineage, ctx.transition_lineage
    )
    assert consistent is True
    assert observation.shadow_currently_active is True

    empty_observation, empty_consistent = evaluate_live_activation(
        ctx.evidence, ctx.transition_lineage, []
    )
    assert empty_consistent is False
    assert empty_observation.live_fork_detected is True
