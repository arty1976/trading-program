from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_reset_authorization_gate import (
    build_reset_authorization_action,
    evaluate_reset_authorization,
    make_reset_authorization_operator_action,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    ResetAuthorizationJournalState,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    AUTHORIZED_ACTION,
    AUTHORIZED_FROM_STATE,
    AUTHORIZED_TO_STATE,
    DEFAULT_APPROVAL_TTL_HOURS,
    REQUIRED_APPROVAL_COUNT,
    RESET_FALSE_FLAG_KEYS,
    ResetAuthorizationAction,
    ResetAuthorizationActionEvidence,
    ResetAuthorizationEvidence,
    ResetAuthorizationLifecycle,
    ResetAuthorizationStatus,
    approval_expires_at,
)
from backend.tests.p9h_fixtures import (
    P9H_NOW,
    authorize,
    live_activation_state,
    matching_activation_state,
    reset_context,
)


pytestmark = pytest.mark.asyncio


def _empty_state() -> ResetAuthorizationJournalState:
    return ResetAuthorizationJournalState(
        lifecycle=ResetAuthorizationLifecycle.PENDING, action_count=0
    )


async def test_p8u_reset_pins():
    assert AUTHORIZED_ACTION == "RESET"
    assert AUTHORIZED_FROM_STATE == "ROLLED_BACK"
    assert AUTHORIZED_TO_STATE == "DISABLED"
    assert REQUIRED_APPROVAL_COUNT == 2
    assert DEFAULT_APPROVAL_TTL_HOURS == 24


async def test_false_flag_keys_cover_the_spec():
    for key in (
        "transition_applied",
        "reset_applied",
        "rollback_executed",
        "rollback_execution_allowed",
        "ranking_replacement_allowed",
        "candidate_selection_replacement_allowed",
        "adopted_ranking_authoritative",
        "target_weight_replacement_allowed",
        "order_intent_allowed",
        "target_order_path_allowed",
        "oms_submit_allowed",
        "broker_order_allowed",
        "kis_path_allowed",
    ):
        assert key in RESET_FALSE_FLAG_KEYS


async def test_operator_action_fingerprint_roundtrip():
    action = make_reset_authorization_operator_action(
        ResetAuthorizationAction.APPROVE,
        operator_name="alice",
        reason="ok",
        recorded_at=P9H_NOW,
    )
    assert len(action.action_fingerprint) == 64
    data = action.model_dump(mode="python")
    data["operator_name"] = "mallory"
    with pytest.raises(ValueError):
        type(action).model_validate(data)


async def test_action_evidence_identifier_and_pins(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = build_reset_authorization_action(
        ctx.close_evidence,
        ResetAuthorizationAction.APPROVE,
        now=P9H_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=_empty_state(),
    )
    assert evidence.action_id.startswith("RSAA-")
    assert evidence.sequence_index == 0
    assert evidence.close_apply_id == ctx.close_evidence.apply_id
    assert all(getattr(evidence, key) is False for key in RESET_FALSE_FLAG_KEYS)


async def test_action_evidence_tamper_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = build_reset_authorization_action(
        ctx.close_evidence,
        ResetAuthorizationAction.APPROVE,
        now=P9H_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=_empty_state(),
    )
    data = evidence.model_dump(mode="python")
    data["close_fingerprint"] = "f" * 64
    with pytest.raises(ValueError):
        ResetAuthorizationActionEvidence.model_validate(data)


async def test_authorization_evidence_identifier_and_carry_through(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    from backend.portfolio.factor_candidate_reset_authorization_manifest import (
        replay_reset_authorization_journal,
    )

    evidence = evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )
    assert evidence.authorization_id.startswith("RSAE-")
    assert evidence.status is ResetAuthorizationStatus.RESET_AUTHORIZED
    assert evidence.proposed_action == "RESET"
    assert evidence.reset_authorized is True
    # Full chain carry-through from the CTAE close evidence.
    ce = ctx.close_evidence
    assert evidence.close_apply_id == ce.apply_id
    assert evidence.confirm_authorization_id == ce.authorization_id
    assert evidence.confirm_candidate_id == ce.confirm_candidate_id
    assert evidence.rollback_apply_id == ce.source_apply_id
    assert evidence.request_authorization_id == ce.request_authorization_id
    assert evidence.monitoring_candidate_id == ce.monitoring_candidate_id
    assert evidence.summary_id == ce.summary_id
    assert evidence.current_activation_transition_id == ce.applied_transition_id
    assert evidence.source_activation_transition_id == ce.source_transition_id
    assert all(getattr(evidence, key) is False for key in RESET_FALSE_FLAG_KEYS)
    assert evidence.network_calls == 0


async def test_authorization_evidence_tamper_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    from backend.portfolio.factor_candidate_reset_authorization_manifest import (
        replay_reset_authorization_journal,
    )

    evidence = evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )
    data = evidence.model_dump(mode="python")
    data["approval_count"] = 5
    with pytest.raises(ValueError):
        ResetAuthorizationEvidence.model_validate(data)


async def test_authorized_status_requires_verified_binding_and_close(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    from backend.portfolio.factor_candidate_reset_authorization_manifest import (
        replay_reset_authorization_journal,
    )

    evidence = evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )
    for field in ("activation_binding_verified", "chain_close_verified"):
        data = evidence.model_dump(mode="python")
        data[field] = False
        with pytest.raises(ValueError):
            ResetAuthorizationEvidence.model_validate(data)


async def test_expires_at_is_first_approval_plus_ttl():
    from datetime import timedelta

    assert approval_expires_at(P9H_NOW, DEFAULT_APPROVAL_TTL_HOURS) == P9H_NOW + timedelta(
        hours=24
    )
