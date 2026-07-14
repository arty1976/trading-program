from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    CandidateActivateShadowTransitionApplyError,
    apply_activate_shadow_transition,
    preflight_activate_shadow,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_manifest import (
    read_activate_shadow_transition_apply_manifest,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationGovernanceMode,
)
from backend.tests.p9r_fixtures import dispute_readiness
from backend.tests.p9s_fixtures import (
    APPLY_REASON,
    DESIGNATED_OPERATOR,
    OPERATOR_DISPLAY_NAME,
    OTHER_OPERATOR,
    P9S_AFTER_TTL,
    P9S_NOW,
    authorized_context_p9s,
    reload_readiness,
    withdrawn_context_p9s,
)


pytestmark = pytest.mark.asyncio

APPLIED = ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
BLOCKED = ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLY_BLOCKED


def _head_is_still_arm(ctx, journal) -> bool:
    """No new ACTIVATE_SHADOW was appended.

    The lineage legitimately contains a *historical* ACTIVATE_SHADOW from the
    earlier rolled-back cycle (ARM -> SHADOW -> ROLLBACK -> RESET -> re-ARM), so the
    invariant is the head, not the absence of the action.
    """
    return journal[-1].transition_id == ctx.authorization.arm_dry_run_transition_id


async def _apply(session, ctx, *, now=P9S_NOW, principal=DESIGNATED_OPERATOR, **kwargs):
    return await apply_activate_shadow_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        source_gate=ctx.source_gate,
        apply_operator_principal_id=principal,
        apply_operator_display_name=OPERATOR_DISPLAY_NAME,
        reason=APPLY_REASON,
        now=now,
        apply_manifest_path=ctx.apply_manifest,
        **kwargs,
    )


async def _preflight(session, ctx, *, now=P9S_NOW, principal=DESIGNATED_OPERATOR):
    return await preflight_activate_shadow(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        source_gate=ctx.source_gate,
        apply_operator_principal_id=principal,
        now=now,
    )


async def test_one_operator_two_steps_then_apply_succeeds(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        before = read_ranking_activation_journal(ctx.activation_journal)
        result = await _apply(session, ctx)
        after = read_ranking_activation_journal(ctx.activation_journal)

    evidence = result.evidence
    transition = result.transition

    assert evidence.status is APPLIED
    assert evidence.transition_applied is True
    assert evidence.activate_shadow_applied is True
    assert evidence.shadow_activated is True
    assert evidence.shadow_active is True

    # Exactly one new CRAT, appended through the P8U machine + manifest.
    assert len(after) == len(before) + 1
    assert after[-1].transition_id == transition.transition_id
    assert transition.action.value == "ACTIVATE_SHADOW"
    assert transition.from_state.value == "DRY_RUN_ARMED"
    assert transition.to_state.value == "SHADOW_ACTIVE"
    assert transition.output_mode.value == "DUAL_WRITE_SHADOW"
    assert transition.previous_transition_id == (
        ctx.authorization.arm_dry_run_transition_id
    )

    # Single-operator governance, no second person anywhere.
    assert transition.schema_version == "p8u.v2"
    assert (
        transition.governance_mode
        is RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    )
    assert transition.co_operator_action is None
    assert transition.governance_proof is not None
    assert transition.operator_action.operator_principal_id == DESIGNATED_OPERATOR
    assert evidence.apply_operator_principal_id == DESIGNATED_OPERATOR
    assert evidence.designated_operator_principal_id == DESIGNATED_OPERATOR
    assert evidence.co_operator_required is False
    assert evidence.required_real_operator_count == 1
    assert evidence.required_authorization_action_count == 2
    assert evidence.initiate_action_id != evidence.confirm_action_id
    assert evidence.initiate_action_fingerprint != evidence.confirm_action_fingerprint
    assert evidence.resulting_activation_state.value == "SHADOW_ACTIVE"
    assert evidence.resulting_output_mode.value == "DUAL_WRITE_SHADOW"

    # One SATE evidence row.
    records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)
    assert len(records) == 1
    assert records[0].apply_id == evidence.apply_id


async def test_apply_leaves_every_replacement_and_order_flag_false(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)

    evidence = result.evidence
    transition = result.transition

    assert evidence.network_calls == 0
    assert evidence.rollout_started is False
    assert evidence.dual_write_capture_started is False
    assert evidence.capture_execution_started is False
    assert evidence.adopted_ranking_authoritative is False
    assert evidence.ranking_application_allowed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.candidate_selection_replacement_allowed is False
    assert evidence.target_weight_replacement_allowed is False
    assert evidence.order_intent_allowed is False
    assert evidence.oms_submit_allowed is False
    assert evidence.broker_order_allowed is False
    assert evidence.kis_path_allowed is False
    assert evidence.rollback_executed is False
    assert evidence.submitted is False
    assert evidence.signing_allowed is False
    assert evidence.live_auto_enabled is False
    assert evidence.kis_real_order_enabled is False

    # The P8U row itself keeps the legacy ranking authoritative.
    assert transition.adopted_ranking_authoritative is False
    assert transition.ranking_replacement_allowed is False
    assert transition.candidate_selection_replacement_allowed is False
    assert transition.network_calls == 0


async def test_preflight_mutates_nothing(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        before = read_ranking_activation_journal(ctx.activation_journal)
        preflight = await _preflight(session, ctx)
        after = read_ranking_activation_journal(ctx.activation_journal)

    assert preflight.blocked is False
    assert [item.transition_id for item in before] == [
        item.transition_id for item in after
    ]
    assert not ctx.apply_manifest.exists()


async def test_second_apply_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        first = await _apply(session, ctx)
        assert first.evidence.status is APPLIED
        after_first = read_ranking_activation_journal(ctx.activation_journal)

        second = await _apply(session, ctx)
        after_second = read_ranking_activation_journal(ctx.activation_journal)

    assert second.evidence.status is BLOCKED
    assert second.transition is None
    assert second.evidence.activate_shadow_applied is False
    assert "P9S_ACTIVATE_SHADOW_ALREADY_APPLIED" in second.evidence.reason_codes
    # The journal did not grow, and its head is still the single applied CRAT.
    assert len(after_second) == len(after_first)
    assert after_second[-1].transition_id == first.evidence.applied_transition_id


async def test_another_principal_cannot_apply(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx, principal=OTHER_OPERATOR)
        journal = read_ranking_activation_journal(ctx.activation_journal)

    assert result.evidence.status is BLOCKED
    assert result.transition is None
    assert result.evidence.same_principal_verified is False
    assert "P9S_APPLY_PRINCIPAL_MISMATCH" in result.evidence.reason_codes
    assert _head_is_still_arm(ctx, journal)


async def test_display_name_alias_cannot_bypass_principal_mismatch(
    p9q_database, tmp_path
):
    """A convincing display name is audit metadata; identity is the principal id."""
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await apply_activate_shadow_transition(
            session,
            ctx.authorization,
            activation_journal_path=ctx.activation_journal,
            authorization_journal_path=ctx.authorization_journal,
            source_gate=ctx.source_gate,
            apply_operator_principal_id=OTHER_OPERATOR,
            # Impersonating the designated operator's display name changes nothing.
            apply_operator_display_name=OPERATOR_DISPLAY_NAME,
            reason=APPLY_REASON,
            now=P9S_NOW,
            apply_manifest_path=ctx.apply_manifest,
        )

    assert result.evidence.status is BLOCKED
    assert result.evidence.same_principal_verified is False


async def test_expired_authorization_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx, now=P9S_AFTER_TTL)

    assert result.evidence.status is BLOCKED
    assert result.evidence.authorization_within_ttl is False
    assert "P9S_AUTHORIZATION_EXPIRED_AT_APPLY" in result.evidence.reason_codes
    assert result.transition is None


async def test_withdrawn_authorization_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await withdrawn_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)
        journal = read_ranking_activation_journal(ctx.activation_journal)

    assert result.evidence.status is BLOCKED
    assert result.evidence.authorization_still_authorized is False
    assert "P9S_AUTHORIZATION_REJECTED_OR_WITHDRAWN" in result.evidence.reason_codes
    assert _head_is_still_arm(ctx, journal)


async def test_broken_authorization_journal_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        with ctx.authorization_journal.open("a", encoding="utf-8") as handle:
            handle.write("{not json}\n")
        result = await _apply(session, ctx)

    assert result.evidence.status is BLOCKED
    assert result.evidence.authorization_journal_replay_verified is False
    assert "P9S_AUTHORIZATION_JOURNAL_REPLAY_FAILED" in result.evidence.reason_codes
    assert result.transition is None


async def test_readiness_dispute_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        await dispute_readiness(ctx.r_ctx, session, now=P9S_NOW)
        result = await _apply(session, ctx)
        journal = read_ranking_activation_journal(ctx.activation_journal)

    assert result.evidence.status is BLOCKED
    assert result.evidence.readiness_verified is False
    assert result.evidence.authorization_still_authorized is False
    assert _head_is_still_arm(ctx, journal)


async def test_source_gate_drift_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        foreign_gate = ctx.source_gate.model_copy(
            update={"gate_id": "CRRG-" + "0" * 24}
        )
        result = await apply_activate_shadow_transition(
            session,
            ctx.authorization,
            activation_journal_path=ctx.activation_journal,
            authorization_journal_path=ctx.authorization_journal,
            source_gate=foreign_gate,
            apply_operator_principal_id=DESIGNATED_OPERATOR,
            reason=APPLY_REASON,
            now=P9S_NOW,
            apply_manifest_path=ctx.apply_manifest,
        )

    assert result.evidence.status is BLOCKED
    assert result.evidence.source_gate_verified is False
    assert result.transition is None


@pytest.mark.parametrize(
    "flag",
    [
        "co_operator_requested",
        "dual_operator_requested",
        "ranking_replacement_requested",
        "candidate_selection_replacement_requested",
        "adopted_ranking_authoritative_requested",
        "capture_requested",
        "order_intent_requested",
        "oms_submit_requested",
        "kis_path_requested",
        "rollback_execution_requested",
    ],
)
async def test_forbidden_requests_are_refused(p9q_database, tmp_path, flag):
    """Asking for a second operator is a hard error, never a dual-operator fallback."""
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        with pytest.raises(CandidateActivateShadowTransitionApplyError) as excinfo:
            await _apply(session, ctx, **{flag: True})
        journal = read_ranking_activation_journal(ctx.activation_journal)

    assert f"P9S_{flag.upper()}_FORBIDDEN" in str(excinfo.value)
    assert _head_is_still_arm(ctx, journal)


async def test_naive_apply_time_is_refused(p9q_database, tmp_path):
    from datetime import datetime

    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        with pytest.raises(CandidateActivateShadowTransitionApplyError) as excinfo:
            await _apply(session, ctx, now=datetime(2026, 7, 9, 4, 0))

    assert "P9S_TIME_NOT_AWARE" in str(excinfo.value)


async def test_blocked_apply_writes_blocked_evidence_only(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx, principal=OTHER_OPERATOR)
        records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)

    assert len(records) == 1
    assert records[0].status is BLOCKED
    assert records[0].applied_transition_id is None
    assert records[0].transition_applied is False
    assert result.evidence.applied_at is None


async def test_machine_failure_creates_no_success_evidence(
    monkeypatch, p9q_database, tmp_path
):
    import backend.portfolio.factor_candidate_activate_shadow_transition_applier as applier

    def _boom(*_args, **_kwargs):
        raise RuntimeError("P8U machine unavailable")

    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        monkeypatch.setattr(applier, "build_ranking_activation_transition", _boom)
        with pytest.raises(RuntimeError):
            await _apply(session, ctx)
        journal = read_ranking_activation_journal(ctx.activation_journal)
        records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)

    assert _head_is_still_arm(ctx, journal)
    assert not any(item.status is APPLIED for item in records)


async def test_append_failure_creates_no_success_evidence(
    monkeypatch, p9q_database, tmp_path
):
    import backend.portfolio.factor_candidate_activate_shadow_transition_applier as applier

    def _boom(*_args, **_kwargs):
        raise RuntimeError("journal append failed")

    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        monkeypatch.setattr(applier, "append_ranking_activation_transition", _boom)
        with pytest.raises(RuntimeError):
            await _apply(session, ctx)
        journal = read_ranking_activation_journal(ctx.activation_journal)
        records = read_activate_shadow_transition_apply_manifest(ctx.apply_manifest)

    assert _head_is_still_arm(ctx, journal)
    assert not any(item.status is APPLIED for item in records)


async def test_apply_calls_the_p8u_machine_exactly_once(
    monkeypatch, p9q_database, tmp_path
):
    import backend.portfolio.factor_candidate_activate_shadow_transition_applier as applier

    calls = {"build": 0, "append": 0}
    real_build = applier.build_ranking_activation_transition
    real_append = applier.append_ranking_activation_transition

    def _build(*args, **kwargs):
        calls["build"] += 1
        return real_build(*args, **kwargs)

    def _append(*args, **kwargs):
        calls["append"] += 1
        return real_append(*args, **kwargs)

    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        monkeypatch.setattr(applier, "build_ranking_activation_transition", _build)
        monkeypatch.setattr(applier, "append_ranking_activation_transition", _append)
        result = await _apply(session, ctx)

    assert result.evidence.status is APPLIED
    assert calls == {"build": 1, "append": 1}


async def test_apply_never_runs_capture(p9q_database, tmp_path):
    """P9S enables shadow output; it never runs P8V/P8W capture itself."""
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)

    assert result.evidence.status is APPLIED
    assert result.evidence.dual_write_capture_started is False
    assert result.evidence.capture_execution_started is False
    assert result.evidence.network_calls == 0
