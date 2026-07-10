from __future__ import annotations

import socket

import pytest

from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    NewRolloutReadinessContractError,
    assert_new_rollout_ready_candidate,
    build_new_rollout_readiness_observation,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessReviewDecision,
    NewRolloutReadinessStatus as Status,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_review_rules import (
    derive_new_rollout_readiness_status,
)
from backend.tests.p9e_fixtures import P9E_NOW
from backend.tests.p9l_fixtures import (
    P9L_NOW,
    persist_sources,
    readiness_context,
    record_readiness,
)


pytestmark = pytest.mark.asyncio


async def test_observation_clean_cycle_is_ready(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        stored_reset, stored_authorization, stored_close = await persist_sources(
            session, ctx
        )
        observation, codes, confirm, reset = build_new_rollout_readiness_observation(
            stored_reset,
            stored_authorization,
            stored_close,
            ctx.live_activation_lineage(),
        )
    assert observation.structural_ok is True
    assert observation.activation_binding_verified is True
    assert observation.authorization_valid_at_apply is True
    assert (
        derive_new_rollout_readiness_status(observation, [])
        is Status.NEW_ROLLOUT_READY_CANDIDATE
    )
    assert confirm is not None and reset is not None


async def test_new_transition_after_reset_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    live = ctx.live_activation_lineage()
    # Duplicate the head so the RESET CRAT is no longer the live head.
    drifted = live + [live[-1]]
    async with p9l_database["factory"]() as session:
        stored_reset, stored_authorization, stored_close = await persist_sources(
            session, ctx
        )
        observation, _codes, _c, _r = build_new_rollout_readiness_observation(
            stored_reset, stored_authorization, stored_close, drifted
        )
    assert observation.activation_binding_verified is False
    assert (
        derive_new_rollout_readiness_status(observation, [])
        is Status.NEW_ROLLOUT_READINESS_BLOCKED
    )


async def test_reset_crat_mismatch_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    live = ctx.live_activation_lineage()
    tampered_head = live[-1].model_copy(update={"adoption_id": "FSA-" + "0" * 24})
    drifted = live[:-1] + [tampered_head]
    async with p9l_database["factory"]() as session:
        stored_reset, stored_authorization, stored_close = await persist_sources(
            session, ctx
        )
        observation, _codes, _c, _r = build_new_rollout_readiness_observation(
            stored_reset, stored_authorization, stored_close, drifted
        )
    # A mutated head no longer matches the recorded RESET CRAT id.
    assert observation.activation_binding_verified is False
    assert (
        derive_new_rollout_readiness_status(observation, [])
        is Status.NEW_ROLLOUT_READINESS_BLOCKED
    )


async def test_empty_activation_lineage_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        stored_reset, stored_authorization, stored_close = await persist_sources(
            session, ctx
        )
        observation, _codes, _c, _r = build_new_rollout_readiness_observation(
            stored_reset, stored_authorization, stored_close, []
        )
    assert observation.activation_binding_verified is False


async def test_dispute_overrides_ack_in_derivation():
    from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
        ConfirmTransitionPersistenceStatus,
    )
    from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
        NewRolloutReadinessObservation,
        NewRolloutReadinessReview,
    )
    from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
        ResetTransitionPersistenceStatus,
    )

    clean = NewRolloutReadinessObservation(
        structural_ok=True,
        reset_cycle_status=ResetTransitionPersistenceStatus.RESET_CYCLE_CLOSED,
        rollback_chain_close_status=(
            ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED
        ),
        authorization_granted=True,
        authorization_snapshot_verified=True,
        authorization_valid_at_apply=True,
        authorization_currently_expired=False,
        authorization_revoked_after_evidence=False,
        activation_binding_verified=True,
        reset_replay_verified=True,
        rollback_close_replay_verified=True,
        observed_activation_state="DISABLED",
        observed_output_mode="NONE",
    )
    from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
        new_rollout_readiness_review_fingerprint,
    )

    def _review(decision: str) -> NewRolloutReadinessReview:
        payload = {
            "readiness_id": "NRRE-" + "0" * 24,
            "operator_name": "alice",
            "decision": decision,
            "reason": "looks good" if decision == "ACK" else "hold it",
            "reviewed_at": P9L_NOW,
        }
        return NewRolloutReadinessReview(
            review_id="NRRR-" + new_rollout_readiness_review_fingerprint(payload)[:24],
            **payload,
        )

    ack = _review("ACK")
    dispute = _review("DISPUTE")
    assert derive_new_rollout_readiness_status(clean, [ack]) is (
        Status.NEW_ROLLOUT_READY_CANDIDATE
    )
    assert derive_new_rollout_readiness_status(clean, [ack, dispute]) is (
        Status.NEW_ROLLOUT_READINESS_DISPUTED
    )


async def test_review_cannot_make_blocked_ready(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    drifted = ctx.live_activation_lineage()[:-1]
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx, live_lineage=drifted)
        repo = NewRolloutReadinessRepository(session)
        await repo.record_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="ACK",
            reason="please pass",
            now=P9L_NOW,
            live_activation_lineage=drifted,
        )
        stored = await repo.get_readiness(
            evidence.readiness_id, now=P9L_NOW, live_activation_lineage=drifted
        )
    assert stored.evidence_status is Status.NEW_ROLLOUT_READINESS_BLOCKED


async def test_assert_ready_candidate_rejects_disputed(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        await session.commit()
        await submit_confirm_transition_review(
            session,
            evidence.rollback_close_id,
            operator_name="carol",
            decision="DISPUTE",
            reason="disputed",
            now=P9E_NOW,
        )
        stored = await NewRolloutReadinessRepository(session).get_readiness(
            evidence.readiness_id, now=P9L_NOW
        )
    with pytest.raises(NewRolloutReadinessContractError):
        assert_new_rollout_ready_candidate(stored)


async def test_record_path_makes_zero_network_calls(
    p9b_database, p9l_database, tmp_path, monkeypatch
):
    def _forbidden(*_args, **_kwargs):
        raise AssertionError("network call attempted")

    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    monkeypatch.setattr(socket, "create_connection", _forbidden)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        stored = await NewRolloutReadinessRepository(session).get_readiness(
            evidence.readiness_id, now=P9L_NOW
        )
    assert evidence.network_calls == 0
    assert stored.evidence.new_rollout_started is False
    assert stored.evidence.transition_applied is False
