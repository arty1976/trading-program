from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    ShadowActivationAuthorizationBuildError,
    evaluate_shadow_activation_authorization,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    replay_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationLifecycle,
    ShadowActivationAuthorizationStatus,
)
from backend.tests.p9r_fixtures import (
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9R_AFTER_COOLDOWN,
    P9R_AFTER_TTL,
    P9R_AT_COOLDOWN,
    P9R_AT_TTL,
    P9R_BEFORE_COOLDOWN,
    P9R_NOW,
    blocked_context_p9r,
    clean_context_p9r,
    confirm,
    dispute_readiness,
    disputed_context_p9r,
    drifted_lineage,
    initiate,
    make_action,
    p9r_policy,
    post_apply_revoked_context_p9r,
    reject,
    reload_readiness,
    withdraw,
)


pytestmark = pytest.mark.asyncio

AUTHORIZED = ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
AWAITING = ShadowActivationAuthorizationStatus.AUTHORIZATION_AWAITING_CONFIRMATION
PENDING = ShadowActivationAuthorizationStatus.AUTHORIZATION_PENDING
BLOCKED = ShadowActivationAuthorizationStatus.AUTHORIZATION_BLOCKED
REJECTED = ShadowActivationAuthorizationStatus.AUTHORIZATION_REJECTED
WITHDRAWN = ShadowActivationAuthorizationStatus.AUTHORIZATION_WITHDRAWN
EXPIRED = ShadowActivationAuthorizationStatus.AUTHORIZATION_EXPIRED


def _evaluate(ctx, *, now=P9R_NOW, stored=None, live_lineage=None, **kwargs):
    return evaluate_shadow_activation_authorization(
        ctx.stored if stored is None else stored,
        journal_state=replay_shadow_activation_authorization_journal(ctx.journal_path),
        activation_lineage=(
            ctx.live_lineage if live_lineage is None else live_lineage
        ),
        now=now,
        policy=ctx.policy,
        **kwargs,
    )


async def test_empty_journal_is_authorization_pending(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _evaluate(ctx)

    assert evidence.status is PENDING
    assert evidence.lifecycle is ShadowActivationAuthorizationLifecycle.PENDING
    assert evidence.completed_confirmation_count == 0
    assert evidence.shadow_activation_authorized is False
    assert evidence.required_operator_count == 1
    assert evidence.required_confirmation_count == 2


async def test_single_initiate_awaits_confirmation(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = initiate(ctx)
        evidence = _evaluate(ctx)

    assert evidence.status is AWAITING
    assert evidence.lifecycle is ShadowActivationAuthorizationLifecycle.INITIATED
    assert evidence.completed_confirmation_count == 1
    assert evidence.shadow_activation_authorized is False
    assert evidence.initiated_by_principal_id == DESIGNATED_OPERATOR
    assert evidence.confirmed_by_principal_id is None
    assert evidence.initiated_at == P9R_NOW
    assert evidence.earliest_confirm_at == P9R_AT_COOLDOWN
    assert evidence.expires_at == P9R_AT_TTL
    assert record.action_id.startswith("SHAA-")


async def test_same_operator_confirm_after_cooldown_authorizes(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert evidence.status is AUTHORIZED
    assert evidence.lifecycle is ShadowActivationAuthorizationLifecycle.AUTHORIZED
    assert evidence.shadow_activation_authorized is True
    assert evidence.completed_confirmation_count == 2
    assert evidence.initiated_by_principal_id == evidence.confirmed_by_principal_id
    assert evidence.confirmed_by_principal_id == DESIGNATED_OPERATOR
    assert evidence.cooldown_satisfied is True
    assert evidence.authorization_within_ttl is True
    assert evidence.same_principal_verified is True
    assert evidence.authorization_id.startswith("SHAE-")
    assert evidence.proposed_action.value == "ACTIVATE_SHADOW"
    assert evidence.proposed_from_state.value == "DRY_RUN_ARMED"
    assert evidence.proposed_to_state.value == "SHADOW_ACTIVE"
    assert evidence.proposed_output_mode.value == "DUAL_WRITE_SHADOW"


async def test_confirm_exactly_at_cooldown_boundary_is_allowed(p9q_database, tmp_path):
    """Documented convention: the cooldown boundary is inclusive."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AT_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AT_COOLDOWN)

    assert evidence.confirmed_at == evidence.earliest_confirm_at
    assert evidence.status is AUTHORIZED
    assert evidence.cooldown_satisfied is True


async def test_confirm_before_cooldown_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_BEFORE_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_BEFORE_COOLDOWN)

    assert "P9R_COOLDOWN_NOT_ELAPSED" in str(excinfo.value)
    assert evidence.status is AWAITING
    assert evidence.shadow_activation_authorized is False


async def test_confirm_exactly_at_ttl_boundary_is_allowed(p9q_database, tmp_path):
    """Documented convention: the TTL boundary is inclusive."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AT_TTL)
        evidence = _evaluate(ctx, now=P9R_AT_TTL)

    assert evidence.confirmed_at == evidence.expires_at
    assert evidence.status is AUTHORIZED
    assert evidence.authorization_within_ttl is True


async def test_confirm_after_ttl_expires(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AFTER_TTL)
        evidence = _evaluate(ctx, now=P9R_AFTER_TTL)

    assert "P9R_AUTHORIZATION_EXPIRED" in str(excinfo.value)
    assert evidence.status is EXPIRED
    assert evidence.authorization_within_ttl is False
    assert evidence.shadow_activation_authorized is False


async def test_ttl_starts_at_initiate_and_cannot_be_reset(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        # A second INITIATE is the only way to restart the clock, and it is refused.
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx, now=P9R_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert "P9R_DUPLICATE_INITIATE" in str(excinfo.value)
    assert evidence.initiated_at == P9R_NOW
    assert evidence.expires_at == P9R_AT_TTL


async def test_cooldown_cannot_be_shortened_after_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        shortened = p9r_policy(minimum_confirmation_delay_seconds=1)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_BEFORE_COOLDOWN, policy=shortened)

    assert "P9R_POLICY_DRIFT" in str(excinfo.value)


async def test_another_operator_cannot_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx, operator_principal_id=OTHER_OPERATOR)
        evidence = _evaluate(ctx)

    assert "P9R_PRINCIPAL_MISMATCH" in str(excinfo.value)
    assert evidence.status is PENDING


async def test_another_operator_cannot_confirm(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AFTER_COOLDOWN, operator_principal_id=OTHER_OPERATOR)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert "P9R_PRINCIPAL_MISMATCH" in str(excinfo.value)
    assert evidence.status is AWAITING
    assert evidence.shadow_activation_authorized is False


async def test_blank_operator_principal_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx, operator_principal_id="   ")

    assert "P9R_OPERATOR_PRINCIPAL_REQUIRED" in str(excinfo.value)


async def test_two_actions_differ_in_id_fingerprint_and_timestamp(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        first = initiate(ctx)
        second = confirm(ctx, now=P9R_AFTER_COOLDOWN)

    assert first.action_id != second.action_id
    assert first.output_fingerprint != second.output_fingerprint
    assert (
        first.operator_action.action_fingerprint
        != second.operator_action.action_fingerprint
    )
    assert first.operator_action.recorded_at != second.operator_action.recorded_at
    assert first.operator_action.recorded_at < second.operator_action.recorded_at
    assert (
        first.operator_action.operator_principal_id
        == second.operator_action.operator_principal_id
    )


async def test_initiate_and_confirm_cannot_share_a_timestamp(p9q_database, tmp_path):
    """Even with a 1-second cooldown, CONFIRM at the INITIATE instant is refused."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        ctx.policy = p9r_policy(minimum_confirmation_delay_seconds=1)
        initiate(ctx)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_NOW)

    assert "P9R_TIMESTAMP_NOT_SEPARATED" in str(excinfo.value)


async def test_confirmation_cannot_be_generated_in_the_initiate_call(
    p9q_database, tmp_path
):
    """One call builds exactly one action; CONFIRM needs a journal with an INITIATE."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = make_action(
            ctx, ShadowActivationAuthorizationActionType.INITIATE, now=P9R_NOW
        )
        assert (
            record.operator_action.action
            is ShadowActivationAuthorizationActionType.INITIATE
        )
        # The empty journal cannot yield a CONFIRM in the same breath.
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            make_action(
                ctx,
                ShadowActivationAuthorizationActionType.CONFIRM,
                now=P9R_AFTER_COOLDOWN,
            )

    assert "P9R_CONFIRM_WITHOUT_INITIATE" in str(excinfo.value)


async def test_second_confirm_after_authorization_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AT_TTL)

    assert "P9R_ALREADY_AUTHORIZED" in str(excinfo.value)


async def test_reject_is_terminal(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        reject(ctx, now=P9R_AFTER_COOLDOWN, reason="stand down")
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AT_TTL)

    assert evidence.status is REJECTED
    assert evidence.lifecycle is ShadowActivationAuthorizationLifecycle.REJECTED
    assert evidence.rejected_by_principal_id == DESIGNATED_OPERATOR
    assert evidence.shadow_activation_authorized is False
    assert "P9R_AUTHORIZATION_CLOSED" in str(excinfo.value)


async def test_withdraw_is_terminal(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        withdraw(ctx, now=P9R_AFTER_COOLDOWN, reason="pause rollout")
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AT_TTL)

    assert evidence.status is WITHDRAWN
    assert evidence.lifecycle is ShadowActivationAuthorizationLifecycle.WITHDRAWN
    assert evidence.withdrawn_by_principal_id == DESIGNATED_OPERATOR
    assert evidence.shadow_activation_authorized is False
    assert "P9R_AUTHORIZATION_CLOSED" in str(excinfo.value)


async def test_withdraw_after_authorization_revokes_it(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        authorized = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)
        assert authorized.status is AUTHORIZED

        withdraw(ctx, now=P9R_AT_TTL, reason="revoke shadow activation")
        revoked = _evaluate(ctx, now=P9R_AT_TTL)

    assert revoked.status is WITHDRAWN
    assert revoked.shadow_activation_authorized is False
    assert revoked.withdrawn_by_principal_id == DESIGNATED_OPERATOR
    # The original evidence stays immutable; only the derived status changed.
    assert authorized.shadow_activation_authorized is True
    assert authorized.output_fingerprint != revoked.output_fingerprint


async def test_reject_after_authorization_is_forbidden(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            reject(ctx, now=P9R_AT_TTL)

    assert "P9R_REJECT_AFTER_AUTHORIZATION_FORBIDDEN" in str(excinfo.value)


async def test_confirm_without_initiate_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AFTER_COOLDOWN)

    assert "P9R_CONFIRM_WITHOUT_INITIATE" in str(excinfo.value)


async def test_withdraw_requires_an_initiate_first(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            withdraw(ctx, now=P9R_NOW)

    assert "P9R_INITIATE_REQUIRED" in str(excinfo.value)


async def test_ready_candidate_permits_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        assert ctx.stored.evidence_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"
        record = initiate(ctx)

    assert record.binding.readiness_id == ctx.readiness_id
    assert record.readiness_status == "SHADOW_ACTIVATION_READY_CANDIDATE"


async def test_blocked_readiness_blocks_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await blocked_context_p9r(session, tmp_path)
        assert ctx.stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx)
        evidence = _evaluate(ctx)

    assert "P9R_READINESS_NOT_READY" in str(excinfo.value)
    assert evidence.status is BLOCKED
    assert evidence.readiness_verified is False
    assert evidence.shadow_activation_authorized is False


async def test_disputed_readiness_blocks_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await disputed_context_p9r(session, tmp_path)
        assert ctx.stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx)
        evidence = _evaluate(ctx)

    assert "P9R_READINESS_NOT_READY" in str(excinfo.value)
    assert evidence.status is BLOCKED
    assert "P9R_P9Q_SHADOW_ACTIVATION_READINESS_DISPUTED" in evidence.reason_codes


async def test_post_apply_revocation_blocks_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await post_apply_revoked_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError):
            initiate(ctx)
        evidence = _evaluate(ctx)

    assert ctx.stored.evidence_status.value != "SHADOW_ACTIVATION_READY_CANDIDATE"
    assert evidence.status is BLOCKED
    assert evidence.readiness_verified is False


async def test_readiness_disputed_between_initiate_and_confirm_blocks_confirm(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)

        await dispute_readiness(ctx, session, now=P9R_AFTER_COOLDOWN)
        degraded = await reload_readiness(ctx, session, now=P9R_AFTER_COOLDOWN)
        assert degraded.evidence_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9R_AFTER_COOLDOWN, stored=degraded)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN, stored=degraded)

    assert "P9R_READINESS_NOT_READY" in str(excinfo.value)
    assert evidence.status is BLOCKED
    assert evidence.shadow_activation_authorized is False


@pytest.mark.parametrize(
    "action, code",
    [
        (RankingActivationAction.DISARM, "P9R_DISARM_HEAD"),
        (
            RankingActivationAction.ACTIVATE_SHADOW,
            "P9R_ACTIVATE_SHADOW_ALREADY_APPLIED",
        ),
    ],
)
async def test_live_head_drift_blocks_confirm(p9q_database, tmp_path, action, code):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)

        drifted = drifted_lineage(ctx, action, now=P9R_AFTER_COOLDOWN)
        degraded = await reload_readiness(
            ctx, session, now=P9R_AFTER_COOLDOWN, live_lineage=drifted
        )

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            confirm(
                ctx,
                now=P9R_AFTER_COOLDOWN,
                stored=degraded,
                live_lineage=drifted,
            )
        evidence = _evaluate(
            ctx, now=P9R_AFTER_COOLDOWN, stored=degraded, live_lineage=drifted
        )

    assert isinstance(excinfo.value, ShadowActivationAuthorizationBuildError)
    assert evidence.status is BLOCKED
    assert evidence.activation_binding_verified is False
    assert code in evidence.reason_codes
    assert evidence.shadow_activation_authorized is False


async def test_arm_dry_run_crat_mismatch_blocks(p9q_database, tmp_path):
    """A live head that is not the linked ARM_DRY_RUN CRAT fails closed."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        truncated = ctx.live_lineage[:-1]  # head is now the RESET CRAT

        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx, live_lineage=truncated)
        evidence = _evaluate(ctx, live_lineage=truncated)

    assert "P9R_ACTIVATION_BINDING_DRIFT" in str(excinfo.value)
    assert evidence.status is BLOCKED
    assert evidence.activation_binding_verified is False
    assert "P9R_ARM_DRY_RUN_CRAT_MISMATCH" in evidence.reason_codes
    assert evidence.observed_activation_state.value != "DRY_RUN_ARMED"


async def test_empty_live_lineage_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError):
            initiate(ctx, live_lineage=[])
        evidence = _evaluate(ctx, live_lineage=[])

    assert evidence.status is BLOCKED
    assert "P9R_LIVE_LINEAGE_EMPTY" in evidence.reason_codes
    assert evidence.activation_binding_verified is False


async def test_p8t_gate_mismatch_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        foreign_gate = ctx.source_gate.model_copy(
            update={"gate_id": "CRRG-" + "0" * 24}
        )
        evidence = _evaluate(ctx, current_source_gate=foreign_gate)

    assert evidence.status is BLOCKED
    assert evidence.source_gate_verified is False
    assert evidence.shadow_activation_authorized is False


async def test_authorized_evidence_keeps_every_execution_flag_false(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert evidence.shadow_activation_authorized is True
    assert evidence.network_calls == 0
    assert evidence.transition_applied is False
    assert evidence.arm_dry_run_applied is False
    assert evidence.activate_shadow_applied is False
    assert evidence.shadow_activated is False
    assert evidence.rollout_started is False
    assert evidence.dual_write_started is False
    assert evidence.activation_applied is False
    assert evidence.ranking_application_allowed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.candidate_selection_replacement_allowed is False
    assert evidence.adopted_ranking_authoritative is False
    assert evidence.target_weight_replacement_allowed is False
    assert evidence.order_intent_allowed is False
    assert evidence.target_order_path_allowed is False
    assert evidence.oms_submit_allowed is False
    assert evidence.broker_order_allowed is False
    assert evidence.kis_path_allowed is False
    assert evidence.rollback_executed is False
    assert evidence.rollback_execution_allowed is False
    assert evidence.order_submission_allowed is False
    assert evidence.signing_allowed is False
    assert evidence.submitted is False
    assert evidence.live_auto_enabled is False
    assert evidence.kis_real_order_enabled is False


async def test_forbidden_request_flags_are_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            evaluate_shadow_activation_authorization(
                ctx.stored,
                journal_state=ctx.journal_state,
                activation_lineage=ctx.live_lineage,
                now=P9R_NOW,
                policy=ctx.policy,
                activate_shadow_applied=True,
            )

    assert "P9R_ACTIVATE_SHADOW_APPLIED_FORBIDDEN" in str(excinfo.value)


async def test_naive_timestamps_are_refused(p9q_database, tmp_path):
    from datetime import datetime

    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        with pytest.raises(ShadowActivationAuthorizationBuildError) as excinfo:
            initiate(ctx, now=datetime(2026, 7, 9, 3, 0))

    assert "P9R_TIME_NOT_AWARE" in str(excinfo.value)


async def test_gate_never_calls_the_p8u_machine_or_appends(
    monkeypatch, p9q_database, tmp_path
):
    import backend.portfolio.factor_candidate_ranking_activation_machine as machine
    import backend.portfolio.factor_candidate_ranking_activation_manifest as manifest

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("P9R attempted to mutate P8U")

    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        monkeypatch.setattr(machine, "build_ranking_activation_transition", _forbidden)
        monkeypatch.setattr(
            manifest, "append_ranking_activation_transition", _forbidden
        )
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert evidence.status is AUTHORIZED
    assert evidence.network_calls == 0


async def test_authorization_is_downgraded_when_readiness_later_disputes(
    p9q_database, tmp_path
):
    """An authorized evidence object must not stay consumable after a later dispute."""
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        authorized = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)
        assert authorized.status is AUTHORIZED

        await dispute_readiness(ctx, session, now=P9R_AT_TTL)
        degraded = await reload_readiness(ctx, session, now=P9R_AT_TTL)
        current = _evaluate(ctx, now=P9R_AT_TTL, stored=degraded)

    assert current.status is BLOCKED
    assert current.readiness_verified is False
    assert current.shadow_activation_authorized is False
    # The journal and the original evidence stay immutable.
    assert authorized.shadow_activation_authorized is True


async def test_authorization_is_downgraded_when_live_head_later_drifts(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        assert _evaluate(ctx, now=P9R_AFTER_COOLDOWN).status is AUTHORIZED

        drifted = drifted_lineage(
            ctx, RankingActivationAction.ACTIVATE_SHADOW, now=P9R_AT_TTL
        )
        degraded = await reload_readiness(
            ctx, session, now=P9R_AT_TTL, live_lineage=drifted
        )
        current = _evaluate(
            ctx, now=P9R_AT_TTL, stored=degraded, live_lineage=drifted
        )

    assert current.status is BLOCKED
    assert current.activation_binding_verified is False
    assert current.shadow_activation_authorized is False
    assert "P9R_ACTIVATE_SHADOW_ALREADY_APPLIED" in current.reason_codes


async def test_journal_and_evidence_are_deterministic(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9R_AFTER_COOLDOWN)
        first = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)
        second = _evaluate(ctx, now=P9R_AFTER_COOLDOWN)

    assert first.output_fingerprint == second.output_fingerprint
    assert first.authorization_id == second.authorization_id
