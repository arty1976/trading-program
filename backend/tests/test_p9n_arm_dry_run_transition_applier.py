from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_arm_dry_run_transition_applier import (
    CandidateArmDryRunTransitionApplyError,
    apply_arm_dry_run_transition,
    load_stored_readiness,
    preflight_arm_dry_run_transition_apply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_manifest import (
    read_arm_dry_run_transition_apply_manifest,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessReviewDecision,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.tests.p9m_fixtures import record_action
from backend.tests.p9n_fixtures import (
    P9N_AFTER_TTL,
    P9N_NOW,
    activation_transition_count,
    authorized_arm_dry_run_apply_context,
    current_activation_state,
    evaluate_start_authorization,
)


pytestmark = pytest.mark.asyncio


async def _preflight(session, item, *, operator="alice", now=P9N_NOW):
    transitions = item.live_activation_lineage()
    stored = await load_stored_readiness(
        session, item.authorization, activation_lineage=transitions, now=now
    )
    return preflight_arm_dry_run_transition_apply(
        item.authorization,
        activation_transitions=transitions,
        authorization_state=replay_new_rollout_start_authorization_journal(
            item.authorization_journal
        ),
        stored_readiness=stored,
        source_gate=item.source_gate,
        applier_operator_name=operator,
        now=now,
    )


async def _apply(session, item, *, operator="alice", now=P9N_NOW, **kwargs):
    return await apply_arm_dry_run_transition(
        session,
        item.authorization,
        activation_journal_path=item.activation_journal,
        authorization_journal_path=item.authorization_journal,
        source_gate=item.source_gate,
        applier_operator_name=operator,
        reason="arm dry-run",
        now=now,
        **kwargs,
    )


async def test_preflight_accepts_clean_authorized_sources(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            before = activation_transition_count(item.activation_journal)
            preflight = await _preflight(session, item)

    assert preflight.blocked is False
    assert preflight.authorization_still_authorized is True
    assert preflight.authorization_within_ttl is True
    assert preflight.authorization_journal_replay_verified is True
    assert preflight.readiness_verified is True
    assert preflight.activation_binding_verified is True
    assert preflight.lineage_verified is True
    assert preflight.source_gate_verified is True
    assert preflight.applier_is_approver is True
    assert activation_transition_count(item.activation_journal) == before


async def test_apply_advances_p8u_journal_to_dry_run_armed(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            before = activation_transition_count(item.activation_journal)
            result = await _apply(session, item)

    evidence = result.evidence
    assert evidence.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED
    assert evidence.transition_applied is True
    assert evidence.arm_dry_run_applied is True
    assert evidence.dry_run_armed is True
    assert evidence.shadow_activated is False
    assert evidence.ranking_replacement_allowed is False
    assert result.transition is not None
    assert result.transition.action is RankingActivationAction.ARM_DRY_RUN
    assert result.transition.previous_transition_id == item.authorization.reset_transition_id
    assert result.transition.source_gate_id == item.authorization.source_gate_id
    state = current_activation_state(item.activation_journal)
    assert activation_transition_count(item.activation_journal) == before + 1
    assert state.current_state is RankingRolloutActivationState.DRY_RUN_ARMED
    assert state.output_mode is RankingRolloutOutputMode.DRY_RUN


async def test_p8u_machine_called_exactly_once(
    monkeypatch, p9b_database, p9l_database, tmp_path
):
    import backend.portfolio.factor_candidate_arm_dry_run_transition_applier as applier

    calls = []
    real = applier.build_ranking_activation_transition

    def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(applier, "build_ranking_activation_transition", _spy)
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            await _apply(session, item)

    assert len(calls) == 1
    assert calls[0][0][0] is RankingActivationAction.ARM_DRY_RUN


async def test_second_apply_blocks_because_state_is_already_armed(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            first = await _apply(session, item)
            before_second = activation_transition_count(item.activation_journal)
            second = await _apply(session, item)

    assert first.evidence.transition_applied is True
    assert second.evidence.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLY_BLOCKED
    assert second.evidence.transition_applied is False
    assert "P9N_ARM_DRY_RUN_ALREADY_APPLIED" in second.evidence.reason_codes
    assert activation_transition_count(item.activation_journal) == before_second


async def test_non_approver_blocks_without_touching_journal(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            before = activation_transition_count(item.activation_journal)
            result = await _apply(session, item, operator="mallory")

    assert result.evidence.applier_is_approver is False
    assert result.evidence.transition_applied is False
    assert result.transition is None
    assert activation_transition_count(item.activation_journal) == before


async def test_authorization_withdraw_after_evidence_blocks(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            record_action(
                item.start_ctx,
                "WITHDRAW",
                operator_name="carol",
                now=P9N_NOW + timedelta(minutes=5),
            )
            result = await _apply(session, item)

    assert result.evidence.authorization_still_authorized is False
    assert "P9N_AUTHORIZATION_STATUS_AUTHORIZATION_WITHDRAWN" in result.evidence.reason_codes
    assert result.evidence.transition_applied is False


async def test_authorization_expired_at_apply_blocks(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            result = await _apply(session, item, now=P9N_AFTER_TTL)

    assert result.evidence.authorization_within_ttl is False
    assert "P9N_AUTHORIZATION_EXPIRED_AT_APPLY" in result.evidence.reason_codes
    assert result.evidence.transition_applied is False


async def test_ttl_boundary_is_valid_by_existing_convention(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            result = await _apply(session, item, now=item.authorization.expires_at)

    assert result.evidence.authorization_within_ttl is True
    assert result.evidence.transition_applied is True


async def test_p9l_later_dispute_blocks_fresh_read(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            await NewRolloutReadinessRepository(session).record_review(
                item.readiness_id,
                operator_name="carol",
                decision=NewRolloutReadinessReviewDecision.DISPUTE,
                reason="pause arming",
                now=P9N_NOW,
                live_activation_lineage=item.live_activation_lineage(),
            )
            await session.commit()
            result = await _apply(session, item)

    assert result.evidence.readiness_verified is False
    assert result.evidence.transition_applied is False
    assert any(code.startswith("P9N_READINESS_STATUS_") for code in result.evidence.reason_codes)


async def test_p9m_pending_and_partial_block(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            pending = evaluate_new_rollout_start_authorization(
                item.start_ctx.stored,
                journal_state=replay_new_rollout_start_authorization_journal(
                    tmp_path / "empty-nsaa.jsonl"
                ),
                activation_lineage=item.live_activation_lineage(),
                now=P9N_NOW,
            )
            partial_ctx = item.start_ctx
            # A separate one-approval journal is easier to build in-place by using
            # a fresh path; it remains bound to the same readiness candidate.
            partial_path = tmp_path / "partial-nsaa.jsonl"
            original_path = partial_ctx.journal_path
            partial_ctx.journal_path = partial_path
            record_action(partial_ctx, "APPROVE", operator_name="alice", now=P9N_NOW)
            partial = evaluate_start_authorization(partial_ctx, now=P9N_NOW)
            partial_ctx.journal_path = original_path

            pending_result = await apply_arm_dry_run_transition(
                session,
                pending,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=tmp_path / "empty-nsaa.jsonl",
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="pending must block",
                now=P9N_NOW,
            )
            partial_result = await apply_arm_dry_run_transition(
                session,
                partial,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=partial_path,
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="partial must block",
                now=P9N_NOW,
            )

    assert pending.status is NewRolloutStartAuthorizationStatus.AUTHORIZATION_PENDING
    assert partial.status is NewRolloutStartAuthorizationStatus.AUTHORIZATION_PARTIALLY_APPROVED
    assert pending_result.evidence.transition_applied is False
    assert partial_result.evidence.transition_applied is False


async def test_reject_status_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            reject_path = tmp_path / "reject-nsaa.jsonl"
            original_path = item.start_ctx.journal_path
            item.start_ctx.journal_path = reject_path
            record_action(item.start_ctx, "REJECT", operator_name="alice", now=P9N_NOW)
            rejected = evaluate_start_authorization(item.start_ctx, now=P9N_NOW)
            item.start_ctx.journal_path = original_path
            result = await apply_arm_dry_run_transition(
                session,
                rejected,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=reject_path,
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="reject must block",
                now=P9N_NOW,
            )

    assert rejected.status is NewRolloutStartAuthorizationStatus.AUTHORIZATION_REJECTED
    assert result.evidence.transition_applied is False


async def test_activation_head_drift_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            # Drop the RESET head from the live journal by pointing P9N at a
            # truncated file containing only the previous CONFIRM_ROLLBACK chain.
            drifted = tmp_path / "drifted-activation.jsonl"
            from backend.portfolio.factor_candidate_ranking_activation_manifest import (
                append_ranking_activation_transition,
            )

            for transition in item.live_activation_lineage()[:-1]:
                append_ranking_activation_transition(drifted, transition)
            before = activation_transition_count(item.activation_journal)
            result = await apply_arm_dry_run_transition(
                session,
                item.authorization,
                activation_journal_path=drifted,
                authorization_journal_path=item.authorization_journal,
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="head drift",
                now=P9N_NOW,
            )

    assert result.evidence.head_is_reset is False
    assert result.evidence.transition_applied is False
    assert activation_transition_count(item.activation_journal) == before


async def test_source_gate_mismatch_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            bad_gate = item.source_gate.model_copy(update={"adoption_id": "FSA-" + "0" * 24})
            result = await apply_arm_dry_run_transition(
                session,
                item.authorization,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=item.authorization_journal,
                source_gate=bad_gate,
                applier_operator_name="alice",
                reason="bad gate",
                now=P9N_NOW,
            )

    assert result.evidence.source_gate_verified is False
    assert result.evidence.transition_applied is False


async def test_broken_nsaa_chain_blocks_without_mutation(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            broken = tmp_path / "broken-nsaa.jsonl"
            text = item.authorization_journal.read_text(encoding="utf-8")
            broken.write_text(text.replace("sequence_index\":1", "sequence_index\":7"), encoding="utf-8")
            before = activation_transition_count(item.activation_journal)
            result = await apply_arm_dry_run_transition(
                session,
                item.authorization,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=broken,
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="broken journal",
                now=P9N_NOW,
            )

    assert result.evidence.authorization_journal_replay_verified is False
    assert "P9N_AUTHORIZATION_JOURNAL_REPLAY_FAILED" in result.evidence.reason_codes
    assert result.evidence.transition_applied is False
    assert activation_transition_count(item.activation_journal) == before


async def test_machine_exception_does_not_create_success_manifest(
    monkeypatch, p9b_database, p9l_database, tmp_path
):
    import backend.portfolio.factor_candidate_arm_dry_run_transition_applier as applier

    def _boom(*args, **kwargs):
        raise RuntimeError("machine down")

    monkeypatch.setattr(applier, "build_ranking_activation_transition", _boom)
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            manifest = tmp_path / "p9n.jsonl"
            with pytest.raises(RuntimeError):
                await _apply(session, item, apply_manifest_path=manifest)

    assert not manifest.exists()


async def test_post_append_verification_failure_is_surfaced_fail_closed(
    monkeypatch, p9b_database, p9l_database, tmp_path
):
    import backend.portfolio.factor_candidate_arm_dry_run_transition_applier as applier

    real = applier.read_ranking_activation_journal
    calls = {"count": 0}

    def _flaky(path):
        calls["count"] += 1
        if calls["count"] >= 2:
            return []
        return real(path)

    monkeypatch.setattr(applier, "read_ranking_activation_journal", _flaky)
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            manifest = tmp_path / "p9n.jsonl"
            with pytest.raises(CandidateArmDryRunTransitionApplyError):
                await _apply(session, item, apply_manifest_path=manifest)

    assert not manifest.exists()


async def test_manifest_records_blocked_and_applied_evidence(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            manifest = tmp_path / "p9n-apply.jsonl"
            await _apply(session, item, operator="mallory", apply_manifest_path=manifest)
            await _apply(session, item, operator="alice", apply_manifest_path=manifest)

    records = read_arm_dry_run_transition_apply_manifest(manifest)
    assert [item.status for item in records] == [
        ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLY_BLOCKED,
        ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED,
    ]
