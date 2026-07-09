from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_reset_transition_applier import (
    apply_reset_transition,
    load_stored_close,
    preflight_reset_transition_apply,
)
from backend.portfolio.factor_candidate_reset_transition_manifest import (
    read_reset_transition_apply_manifest,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyStatus,
)
from backend.tests.p9e_fixtures import P9E_NOW
from backend.tests.p9h_fixtures import record_action
from backend.tests.p9i_fixtures import (
    P9I_NOW,
    activation_transition_count,
    authorized_reset_apply_context,
    current_activation_state,
)


pytestmark = pytest.mark.asyncio


async def _preflight(session, item, *, operator="alice", now=P9I_NOW):
    stored = await load_stored_close(session, item.authorization)
    from backend.portfolio.factor_candidate_ranking_activation_manifest import (
        read_ranking_activation_journal,
    )
    from backend.portfolio.factor_candidate_reset_authorization_manifest import (
        replay_reset_authorization_journal,
    )

    return preflight_reset_transition_apply(
        item.authorization,
        activation_transitions=read_ranking_activation_journal(item.activation_journal),
        authorization_state=replay_reset_authorization_journal(
            item.authorization_journal
        ),
        stored_close=stored,
        applier_operator_name=operator,
        now=now,
    )


async def test_preflight_accepts_a_fresh_authorized_reset(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        preflight = await _preflight(session, item)

    assert preflight.blocked is False
    assert preflight.still_authorized is True
    assert preflight.close_still_closed is True
    assert preflight.source_state_ok is True
    assert preflight.head_is_confirm_rollback is True
    assert preflight.binding_verified is True
    assert preflight.applier_is_approver is True


async def test_apply_advances_p8u_journal_to_disabled(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        before = activation_transition_count(item.activation_journal)
        result = await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="alice",
            reason="prepare next rollout",
            now=P9I_NOW,
        )

    evidence = result.evidence
    assert evidence.status is ResetTransitionApplyStatus.RESET_APPLIED
    assert evidence.transition_applied is True
    assert evidence.reset_applied is True
    assert evidence.rollback_executed is False
    assert evidence.ranking_replacement_allowed is False
    assert result.transition is not None
    assert result.transition.action is RankingActivationAction.RESET
    assert result.transition.previous_transition_id == (
        item.authorization.current_activation_transition_id
    )
    state = current_activation_state(item.activation_journal)
    assert activation_transition_count(item.activation_journal) == before + 1
    assert state.current_state is RankingRolloutActivationState.DISABLED
    assert state.output_mode is RankingRolloutOutputMode.NONE


async def test_non_approver_blocks_without_touching_journal(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        before = activation_transition_count(item.activation_journal)
        result = await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="mallory",
            reason="not an approver",
            now=P9I_NOW,
        )

    assert result.evidence.status is ResetTransitionApplyStatus.RESET_APPLY_BLOCKED
    assert result.evidence.applier_is_approver is False
    assert result.evidence.transition_applied is False
    assert result.transition is None
    assert activation_transition_count(item.activation_journal) == before


async def test_withdraw_after_evidence_blocks_apply(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        record_action(
            item.ctx,
            "WITHDRAW",
            operator_name="alice",
            reason="withdraw reset approval",
            now=P9I_NOW,
        )
        result = await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="alice",
            reason="prepare next rollout",
            now=P9I_NOW,
        )

    assert result.evidence.authorization_still_authorized is False
    assert "P9I_AUTHORIZATION_REVOKED_OR_MISMATCHED" in result.evidence.reason_codes
    assert result.evidence.transition_applied is False


async def test_p9e_dispute_after_evidence_blocks_apply(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        await submit_confirm_transition_review(
            session,
            item.close_apply_id,
            operator_name="carol",
            decision="DISPUTE",
            reason="close no longer accepted",
            now=P9E_NOW,
        )
        await session.commit()
        result = await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="alice",
            reason="prepare next rollout",
            now=P9I_NOW,
        )

    assert result.evidence.close_still_closed is False
    assert "P9I_CLOSE_STATUS_REVOKED_OR_MISMATCHED" in result.evidence.reason_codes
    assert result.evidence.transition_applied is False


async def test_second_apply_is_blocked_by_live_p8u_state(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        first = await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="alice",
            reason="prepare next rollout",
            now=P9I_NOW,
        )
        second = await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="alice",
            reason="prepare next rollout again",
            now=P9I_NOW,
        )

    assert first.evidence.transition_applied is True
    assert second.evidence.transition_applied is False
    assert second.evidence.source_state_ok is False
    assert second.evidence.head_is_confirm_rollback is False


async def test_manifest_records_applied_and_blocked_evidence(p9e_database, tmp_path):
    async with p9e_database["factory"]() as session:
        item = await authorized_reset_apply_context(session, tmp_path)
        manifest = tmp_path / "p9i-apply.jsonl"
        await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="mallory",
            reason="not an approver",
            now=P9I_NOW,
            apply_manifest_path=manifest,
        )
        await apply_reset_transition(
            session,
            item.authorization,
            activation_journal_path=item.activation_journal,
            authorization_journal_path=item.authorization_journal,
            applier_operator_name="alice",
            reason="prepare next rollout",
            now=P9I_NOW,
            apply_manifest_path=manifest,
        )

    records = read_reset_transition_apply_manifest(manifest)
    assert [item.status for item in records] == [
        ResetTransitionApplyStatus.RESET_APPLY_BLOCKED,
        ResetTransitionApplyStatus.RESET_APPLIED,
    ]


async def test_no_order_oms_kis_broker_symbols_in_p9i_modules():
    """P9I must not reference any live order / OMS / KIS / broker call path."""
    import inspect

    import backend.portfolio.factor_candidate_reset_transition_applier as applier
    import backend.portfolio.factor_candidate_reset_transition_contracts as contracts
    import backend.portfolio.factor_candidate_reset_transition_manifest as manifest

    for module in (applier, contracts, manifest):
        source = inspect.getsource(module)
        for banned in ("submit_order", "place_order", "OMSClient", "KISClient"):
            assert banned not in source
