from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_transition_applier import (
    CandidateConfirmTransitionApplyError,
    apply_confirm_rollback_transition,
    load_stored_apply,
    preflight_confirm_transition_apply,
)
from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    CandidateConfirmTransitionContractError,
    assert_confirm_transition_applied,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyStatus as Status,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.tests.p9c_fixtures import P9C_NOW, record_action
from backend.tests.p9d_fixtures import (
    P9D_NOW,
    activation_transition_count,
    alternate_rollback_requested_chain,
    authorized_confirm_context,
    dispute_the_apply,
)


pytestmark = pytest.mark.asyncio


async def _apply(session, ctx, *, operator="alice", now=P9D_NOW, manifest=None, **kwargs):
    return await apply_confirm_rollback_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name=operator,
        reason="confirm the rollback",
        now=now,
        apply_manifest_path=manifest,
        **kwargs,
    )


async def test_apply_advances_p8u_journal_to_rolled_back(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        before = activation_transition_count(ctx.activation_journal)
        result = await _apply(session, ctx)

    evidence = result.evidence
    assert evidence.status is Status.ROLLED_BACK_APPLIED
    assert evidence.transition_applied is True
    assert evidence.applied_transition_id == result.transition.transition_id
    assert evidence.resulting_activation_state is RankingRolloutActivationState.ROLLED_BACK
    assert evidence.resulting_output_mode is RankingRolloutOutputMode.NONE
    assert_confirm_transition_applied(evidence)

    # The transition really came from the P8U machine and extends its chain.
    assert result.transition.action is RankingActivationAction.CONFIRM_ROLLBACK
    assert result.transition.from_state is RankingRolloutActivationState.ROLLBACK_REQUESTED
    assert result.transition.previous_transition_id == ctx.authorization.source_transition_id
    assert activation_transition_count(ctx.activation_journal) == before + 1

    state = replay_ranking_activation_journal(ctx.activation_journal)
    assert state.current_state is RankingRolloutActivationState.ROLLED_BACK
    assert state.output_mode is RankingRolloutOutputMode.NONE


async def test_apply_never_executes_a_rollback(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        evidence = (await _apply(session, ctx)).evidence
    assert evidence.rollback_executed is False
    assert evidence.rollback_execution_allowed is False
    assert evidence.candidate_selection_replacement_allowed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.ranking_application_allowed is False
    assert evidence.submitted is False
    assert evidence.oms_submit_attempted is False
    assert evidence.kis_path_allowed is False
    assert evidence.network_calls == 0
    assert "P9D_NO_SYSTEM_ROLLBACK_EXECUTED" in evidence.reason_codes
    assert "P9D_SHADOW_DUAL_WRITE_CLOSED" in evidence.reason_codes


async def test_lineage_ids_carried_through(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        evidence = (await _apply(session, ctx)).evidence
    assert evidence.source_apply_id == ctx.apply_id
    assert evidence.confirm_candidate_id == ctx.authorization.confirm_candidate_id
    assert evidence.request_authorization_id == ctx.authorization.request_authorization_id
    assert evidence.monitoring_candidate_id == ctx.authorization.monitoring_candidate_id
    assert evidence.summary_id == ctx.authorization.summary_id


async def test_double_apply_is_blocked_and_journal_unchanged(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        await _apply(session, ctx)
        after_first = activation_transition_count(ctx.activation_journal)
        result = await _apply(session, ctx)
    assert result.evidence.status is Status.CONFIRM_APPLY_BLOCKED
    assert result.transition is None
    assert "P9D_ACTIVATION_STATE_NOT_ROLLBACK_REQUESTED" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == after_first


async def test_p9b_dispute_after_p9c_approvals_blocks(p9b_database, tmp_path):
    """The gap P9C alone could not close: a DISPUTE recorded after authorization."""
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        await dispute_the_apply(session, ctx, operator="bob")
        before = activation_transition_count(ctx.activation_journal)
        result = await _apply(session, ctx)
    assert result.evidence.status is Status.CONFIRM_APPLY_BLOCKED
    assert result.evidence.confirm_candidate_still_valid is False
    assert "P9D_CONFIRM_CANDIDATE_REVOKED_OR_MISMATCHED" in result.evidence.reason_codes
    assert "confirm_rollback_candidate" in result.evidence.missing_inputs
    assert activation_transition_count(ctx.activation_journal) == before


async def test_p9c_withdraw_after_authorization_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        from backend.portfolio.factor_candidate_rollback_transition_repository import (
            RollbackTransitionRepository,
        )

        stored = await RollbackTransitionRepository(session).get_apply(ctx.apply_id)
        record_action(
            ctx.authorization_journal,
            stored.confirm_candidates[0],
            "WITHDRAW",
            operator_name="carol",
            now=P9C_NOW + timedelta(hours=2),
        )
        before = activation_transition_count(ctx.activation_journal)
        result = await _apply(session, ctx)
    assert result.evidence.status is Status.CONFIRM_APPLY_BLOCKED
    assert result.evidence.authorization_still_authorized is False
    assert "P9D_AUTHORIZATION_REVOKED_OR_MISMATCHED" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == before


async def test_expired_authorization_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        before = activation_transition_count(ctx.activation_journal)
        result = await _apply(session, ctx, now=P9C_NOW + timedelta(hours=25))
    assert result.evidence.status is Status.CONFIRM_APPLY_BLOCKED
    assert result.evidence.authorization_within_ttl is False
    assert "P9D_AUTHORIZATION_EXPIRED" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == before


async def test_applier_must_be_an_approver(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        before = activation_transition_count(ctx.activation_journal)
        result = await _apply(session, ctx, operator="mallory")
    assert result.evidence.status is Status.CONFIRM_APPLY_BLOCKED
    assert "P9D_APPLIER_NOT_APPROVER" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == before


async def test_both_approvers_may_apply(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        result = await _apply(session, ctx, operator="bob")
    assert result.evidence.status is Status.ROLLED_BACK_APPLIED
    assert result.evidence.applier_operator_name == "bob"


async def test_stale_transition_binding_blocks_in_preflight(p9b_database, tmp_path):
    """Same gate/adoption and still ROLLBACK_REQUESTED, but a different CRAT head."""
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        stored_apply = await load_stored_apply(session, ctx.authorization)
        preflight = preflight_confirm_transition_apply(
            ctx.authorization,
            activation_transitions=alternate_rollback_requested_chain(),
            authorization_state=replay_confirm_authorization_journal(
                ctx.authorization_journal
            ),
            stored_apply=stored_apply,
            applier_operator_name="alice",
            now=P9D_NOW,
        )
    assert preflight.blocked is True
    assert preflight.binding_verified is False
    assert preflight.source_state_ok is True  # still ROLLBACK_REQUESTED
    assert "P9D_ACTIVATION_TRANSITION_BINDING_MISMATCH" in preflight.reason_codes
    assert "P9D_ADOPTION_BINDING_MISMATCH" not in preflight.reason_codes
    assert "P9D_SOURCE_GATE_BINDING_MISMATCH" not in preflight.reason_codes


async def test_preflight_passes_on_a_clean_context(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        stored_apply = await load_stored_apply(session, ctx.authorization)
        preflight = preflight_confirm_transition_apply(
            ctx.authorization,
            activation_transitions=read_ranking_activation_journal(ctx.activation_journal),
            authorization_state=replay_confirm_authorization_journal(
                ctx.authorization_journal
            ),
            stored_apply=stored_apply,
            applier_operator_name="alice",
            now=P9D_NOW,
        )
    assert preflight.blocked is False
    assert preflight.binding_verified is True
    assert preflight.still_authorized is True
    assert preflight.within_ttl is True
    assert preflight.candidate_still_valid is True
    assert "P9D_APPLY_PRECONDITIONS_MET" in preflight.reason_codes
    # Preflight touched nothing.
    assert activation_transition_count(ctx.activation_journal) == 3


async def test_missing_stored_apply_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        preflight = preflight_confirm_transition_apply(
            ctx.authorization,
            activation_transitions=read_ranking_activation_journal(ctx.activation_journal),
            authorization_state=replay_confirm_authorization_journal(
                ctx.authorization_journal
            ),
            stored_apply=None,
            applier_operator_name="alice",
            now=P9D_NOW,
        )
    assert preflight.blocked is True
    assert preflight.candidate_still_valid is False


@pytest.mark.parametrize(
    "kwargs,marker",
    [
        ({"rollback_execution_requested": True}, "ROLLBACK_EXECUTION_FORBIDDEN"),
        ({"candidate_selection_replacement_requested": True}, "SELECTION_REPLACEMENT_FORBIDDEN"),
        ({"ranking_replacement_requested": True}, "RANKING_REPLACEMENT_FORBIDDEN"),
    ],
)
async def test_forbidden_requests_rejected_before_any_journal_write(
    p9b_database, tmp_path, kwargs, marker
):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        before = activation_transition_count(ctx.activation_journal)
        with pytest.raises(CandidateConfirmTransitionApplyError) as exc:
            await _apply(session, ctx, **kwargs)
    assert marker in str(exc.value)
    assert activation_transition_count(ctx.activation_journal) == before


async def test_naive_now_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        with pytest.raises(CandidateConfirmTransitionApplyError) as exc:
            await _apply(session, ctx, now=datetime(2026, 7, 8, 15, 0))
    assert "TIME_NOT_AWARE" in str(exc.value)


async def test_blocked_evidence_fails_the_applied_contract(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        result = await _apply(session, ctx, operator="mallory")
    with pytest.raises(CandidateConfirmTransitionContractError) as exc:
        assert_confirm_transition_applied(result.evidence)
    assert "TRANSITION_NOT_APPLIED" in str(exc.value)


async def test_apply_records_manifest(p9b_database, tmp_path):
    from backend.portfolio.factor_candidate_confirm_transition_manifest import (
        read_applied_confirm_transition_ids,
        read_confirm_transition_apply_manifest,
    )

    manifest = tmp_path / "apply.jsonl"
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        result = await _apply(session, ctx, manifest=manifest)
    records = read_confirm_transition_apply_manifest(manifest)
    assert [r.apply_id for r in records] == [result.evidence.apply_id]
    assert read_applied_confirm_transition_ids(manifest) == [result.transition.transition_id]


async def test_blocked_apply_is_also_recorded(p9b_database, tmp_path):
    from backend.portfolio.factor_candidate_confirm_transition_manifest import (
        read_applied_confirm_transition_ids,
        read_confirm_transition_apply_manifest,
    )

    manifest = tmp_path / "apply.jsonl"
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        await _apply(session, ctx, operator="mallory", manifest=manifest)
    records = read_confirm_transition_apply_manifest(manifest)
    assert len(records) == 1
    assert records[0].status is Status.CONFIRM_APPLY_BLOCKED
    assert read_applied_confirm_transition_ids(manifest) == []
