from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_shadow_activation_readiness import (
    KisShadowActivationReadinessLineageRecord as LineageRow,
    KisShadowActivationReadinessRecord as ReadinessRow,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
    ShadowActivationReadinessRepositoryError,
)
from backend.tests.p8u_fixtures import operator
from backend.tests.p9o_fixtures import P9O_NOW
from backend.tests.p9q_fixtures import (
    P9Q_AFTER_TTL,
    P9Q_NOW,
    blocked_p9o_context_p9q,
    clean_context_p9q,
    later_p9l_dispute_context_p9q,
    post_apply_withdraw_context_p9q,
    record_shadow_readiness_p9q,
    revoke_before_apply,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    read_new_rollout_start_authorization_journal,
)
from backend.tests.p9p_fixtures import record_authorization_p9p


pytestmark = pytest.mark.asyncio


async def test_clean_sources_record_ready_candidate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        receipt, evidence, lineage = await record_shadow_readiness_p9q(session, ctx)
        stored = await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )

    assert receipt.stored is True
    assert receipt.lineage_row_count == len(lineage)
    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"
    assert stored.evidence.shadow_activation_ready_candidate is True
    assert stored.evidence.arm_dry_run_transition_id == ctx.stored_arm.evidence.applied_transition_id
    assert stored.evidence.observed_activation_head == ctx.stored_arm.evidence.applied_transition_id


async def test_idempotent_duplicate_record(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, lineage = await record_shadow_readiness_p9q(session, ctx)
        second = await ShadowActivationReadinessRepository(
            session
        ).record_shadow_activation_readiness(evidence, lineage=lineage, now=P9Q_NOW)

    assert second.stored is False
    assert second.idempotent is True


async def test_conflicting_duplicate_fails_closed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, lineage = await record_shadow_readiness_p9q(session, ctx)
        await session.execute(
            update(ReadinessRow)
            .where(ReadinessRow.readiness_id == evidence.readiness_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(ShadowActivationReadinessRepositoryError):
            await ShadowActivationReadinessRepository(
                session
            ).record_shadow_activation_readiness(
                evidence, lineage=lineage, now=P9Q_NOW
            )


async def test_p9o_blocked_source_blocks_p9q(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await blocked_p9o_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)

    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"
    assert "P9Q_P9O_BLOCKED" in evidence.reason_codes


async def test_p9o_dispute_produces_disputed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        await ArmDryRunTransitionRepository(session).record_review(
            ctx.apply_id,
            operator_name="reviewer",
            decision="DISPUTE",
            reason="pause",
            now=P9O_NOW,
        )
        stored_arm = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9Q_NOW
        )
        ctx = ctx.__class__(
            item=ctx.item,
            stored_arm=stored_arm,
            stored_authorization=ctx.stored_authorization,
            live_lineage=ctx.live_lineage,
        )
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)

    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"
    assert "P9Q_P9O_DISPUTED" in evidence.reason_codes


async def test_post_apply_withdraw_is_disputed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await post_apply_withdraw_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)

    assert evidence.authorization_valid_at_apply is True
    assert evidence.authorization_revoked_after_apply is True
    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"


async def test_revocation_before_apply_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        revoke_before_apply(ctx, operator_name="eve")
        grown = ctx.item.__class__(
            start_ctx=ctx.item.start_ctx,
            evidence=ctx.item.evidence,
            actions=read_new_rollout_start_authorization_journal(
                ctx.item.authorization_journal
            ),
            activation_lineage=ctx.item.activation_lineage,
            consumed_apply=ctx.stored_arm,
        )
        await record_authorization_p9p(session, grown, now=P9Q_NOW)
        from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
            NewRolloutStartAuthorizationRepository,
        )

        stored_auth = await NewRolloutStartAuthorizationRepository(
            session
        ).get_authorization(ctx.authorization_id, now=P9Q_NOW)
        ctx = ctx.__class__(
            item=grown,
            stored_arm=ctx.stored_arm,
            stored_authorization=stored_auth,
            live_lineage=ctx.live_lineage,
        )
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)

    assert evidence.authorization_revoked_before_apply is True
    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"


async def test_ttl_expiry_after_valid_apply_is_informational(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path, now=P9Q_AFTER_TTL)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(
            session, ctx, now=P9Q_AFTER_TTL
        )

    assert evidence.authorization_currently_expired is True
    assert evidence.authorization_expired_after_apply is True
    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"


async def test_later_p9l_dispute_produces_disputed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await later_p9l_dispute_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)

    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"
    assert "P9Q_P9L_DISPUTED" in evidence.reason_codes


async def test_live_disabled_none_blocks_without_marking_historical_p9l_corrupt(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        stored = await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage[:-1],
        )

    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"
    assert stored.evidence.historical_readiness_verified is True


async def test_live_shadow_active_blocks_as_stale_candidate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        shadow = build_ranking_activation_transition(
            RankingActivationAction.ACTIVATE_SHADOW,
            now=P9Q_NOW,
            operator_action=operator(RankingActivationAction.ACTIVATE_SHADOW),
            co_operator_action=operator(
                RankingActivationAction.ACTIVATE_SHADOW, name="risk-op"
            ),
            previous_transition=ctx.live_lineage[-1],
            p8t_gate=ctx.source_gate,
        )
        stored = await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=[*ctx.live_lineage, shadow],
        )

    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"


async def test_repository_does_not_call_p8u_machine_or_append(monkeypatch, p9q_database, tmp_path):
    import backend.portfolio.factor_candidate_ranking_activation_manifest as manifest
    import backend.portfolio.factor_candidate_ranking_activation_machine as machine

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("P9Q attempted to mutate P8U")

    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        monkeypatch.setattr(manifest, "append_ranking_activation_transition", _forbidden)
        monkeypatch.setattr(machine, "build_ranking_activation_transition", _forbidden)
        before = list(ctx.live_lineage)
        await record_shadow_readiness_p9q(session, ctx)

    assert ctx.live_lineage == before


async def test_source_gate_document_mismatch_blocks(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        bad_gate = ctx.source_gate.model_copy(update={"reason_codes": ["DIFFERENT"]})
        _receipt, evidence, _lineage = record = await record_shadow_readiness_p9q(
            session, ctx
        )
        assert record
        stored = await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
            current_source_gate=bad_gate,
        )

    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"


async def test_evidence_column_tamper_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        await session.execute(
            update(ReadinessRow)
            .where(ReadinessRow.readiness_id == evidence.readiness_id)
            .values(new_rollout_readiness_id="NRRE-" + "0" * 24)
        )
        with pytest.raises(ShadowActivationReadinessRepositoryError):
            await ShadowActivationReadinessRepository(
                session
            ).get_shadow_activation_readiness(
                evidence.readiness_id,
                now=P9Q_NOW,
                live_activation_lineage=ctx.live_lineage,
            )


async def test_lineage_tamper_detected(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        row = await session.scalar(
            select(LineageRow).where(
                LineageRow.readiness_id == evidence.readiness_id,
                LineageRow.lineage_type == "P9O_ARM_DRY_RUN_CLOSE",
            )
        )
        await session.execute(
            update(LineageRow)
            .where(LineageRow.id == row.id)
            .values(fingerprint="0" * 64)
        )
        with pytest.raises(ShadowActivationReadinessRepositoryError):
            await ShadowActivationReadinessRepository(
                session
            ).get_shadow_activation_readiness(
                evidence.readiness_id,
                now=P9Q_NOW,
                live_activation_lineage=ctx.live_lineage,
            )
