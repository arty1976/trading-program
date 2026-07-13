from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    build_new_rollout_start_authorization_action,
    evaluate_new_rollout_start_authorization,
    make_new_rollout_start_authorization_operator_action,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    NewRolloutStartAuthorizationJournalState,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    NEW_ROLLOUT_START_FALSE_FLAG_KEYS,
    REQUIRED_APPROVAL_COUNT,
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationLifecycle,
    NewRolloutStartAuthorizationStatus,
    approval_expires_at,
    new_rollout_start_authorization_fingerprint,
)
from backend.tests.p9m_fixtures import (
    P9M_NOW,
    authorization_context,
    authorize_start,
)


pytestmark = pytest.mark.asyncio


def _empty_state() -> NewRolloutStartAuthorizationJournalState:
    return NewRolloutStartAuthorizationJournalState(
        lifecycle=NewRolloutStartAuthorizationLifecycle.PENDING,
        action_count=0,
    )


async def test_p8u_arm_dry_run_pins():
    assert AUTHORIZED_ACTION == "ARM_DRY_RUN"
    assert AUTHORIZED_FROM_STATE == "DISABLED"
    assert AUTHORIZED_TO_STATE == "DRY_RUN_ARMED"
    assert REQUIRED_APPROVAL_COUNT == 2
    assert DEFAULT_APPROVAL_TTL_HOURS == 24


async def test_false_flag_keys_cover_the_spec():
    for key in (
        "rollout_started",
        "transition_applied",
        "arm_dry_run_applied",
        "dry_run_armed",
        "shadow_activated",
        "activation_applied",
        "ranking_application_allowed",
        "ranking_replacement_allowed",
        "candidate_selection_replacement_allowed",
        "adopted_ranking_authoritative",
        "target_weight_replacement_allowed",
        "order_intent_allowed",
        "target_order_path_allowed",
        "oms_submit_allowed",
        "broker_order_allowed",
        "kis_path_allowed",
        "rollback_executed",
        "rollback_execution_allowed",
    ):
        assert key in NEW_ROLLOUT_START_FALSE_FLAG_KEYS


async def test_operator_action_fingerprint_roundtrip():
    action = make_new_rollout_start_authorization_operator_action(
        NewRolloutStartAuthorizationAction.APPROVE,
        operator_name="alice",
        reason="ok",
        recorded_at=P9M_NOW,
    )
    assert len(action.action_fingerprint) == 64
    data = action.model_dump(mode="python")
    data["operator_name"] = "mallory"
    with pytest.raises(ValueError):
        type(action).model_validate(data)


async def test_action_evidence_identifier_and_pins(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = build_new_rollout_start_authorization_action(
        ctx.stored,
        NewRolloutStartAuthorizationAction.APPROVE,
        now=P9M_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=_empty_state(),
        live_activation_lineage=ctx.live_activation_lineage(),
    )
    assert evidence.action_id.startswith("NSAA-")
    assert evidence.sequence_index == 0
    assert evidence.readiness_id == ctx.readiness_id
    assert all(getattr(evidence, key) is False for key in NEW_ROLLOUT_START_FALSE_FLAG_KEYS)


async def test_action_evidence_tamper_rejected(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = build_new_rollout_start_authorization_action(
        ctx.stored,
        NewRolloutStartAuthorizationAction.APPROVE,
        now=P9M_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=_empty_state(),
        live_activation_lineage=ctx.live_activation_lineage(),
    )
    data = evidence.model_dump(mode="python")
    data["readiness_fingerprint"] = "f" * 64
    with pytest.raises(ValueError):
        NewRolloutStartAuthorizationActionEvidence.model_validate(data)


async def test_authorization_evidence_identifier_and_carry_through(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    evidence = evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_activation_lineage(),
        now=P9M_NOW,
    )
    assert evidence.authorization_id.startswith("NSAE-")
    assert evidence.status is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
    assert evidence.proposed_action == "ARM_DRY_RUN"
    assert evidence.start_authorized is True
    assert evidence.readiness_id == ctx.readiness.readiness_id
    assert evidence.readiness_fingerprint == ctx.readiness.output_fingerprint
    assert evidence.reset_apply_id == ctx.readiness.reset_apply_id
    assert evidence.reset_close_id == ctx.readiness.reset_apply_id
    assert evidence.reset_authorization_id == ctx.readiness.reset_authorization_id
    assert evidence.rollback_close_id == ctx.readiness.rollback_close_id
    assert evidence.confirm_transition_id == ctx.readiness.confirm_transition_id
    assert evidence.reset_transition_id == ctx.readiness.reset_transition_id
    assert all(getattr(evidence, key) is False for key in NEW_ROLLOUT_START_FALSE_FLAG_KEYS)
    assert evidence.network_calls == 0
    assert new_rollout_start_authorization_fingerprint(evidence) == evidence.output_fingerprint


async def test_authorization_evidence_tamper_rejected(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    evidence = evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_activation_lineage(),
        now=P9M_NOW,
    )
    data = evidence.model_dump(mode="python")
    data["approval_count"] = 5
    with pytest.raises(ValueError):
        NewRolloutStartAuthorizationEvidence.model_validate(data)


async def test_authorized_status_requires_all_verifications(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    evidence = evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_activation_lineage(),
        now=P9M_NOW,
    )
    for field in (
        "readiness_verified",
        "activation_binding_verified",
        "lineage_verified",
    ):
        data = evidence.model_dump(mode="python")
        data[field] = False
        with pytest.raises(ValueError):
            NewRolloutStartAuthorizationEvidence.model_validate(data)


async def test_expires_at_is_first_approval_plus_ttl():
    assert approval_expires_at(P9M_NOW, DEFAULT_APPROVAL_TTL_HOURS) == P9M_NOW + timedelta(
        hours=24
    )
