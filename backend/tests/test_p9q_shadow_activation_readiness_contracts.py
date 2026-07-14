from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_activation_readiness_contracts import (
    ShadowActivationReadinessContractError,
    assert_shadow_activation_readiness_persistable,
    assert_shadow_activation_ready_candidate,
    build_shadow_activation_readiness_evidence,
)
from backend.tests.p9q_fixtures import (
    P9Q_NOW,
    clean_context_p9q,
    post_apply_withdraw_context_p9q,
    record_shadow_readiness_p9q,
)


pytestmark = pytest.mark.asyncio


async def test_contract_builds_ready_candidate_from_clean_sources(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        evidence, lineage = build_shadow_activation_readiness_evidence(
            ctx.stored_arm,
            ctx.stored_authorization,
            ctx.live_lineage,
            evaluated_at=P9Q_NOW,
            generated_at=P9Q_NOW,
        )

    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"
    assert evidence.arm_dry_run_transition_closed is True
    assert evidence.authorization_valid_at_apply is True
    assert evidence.historical_readiness_verified is True
    assert evidence.source_gate_verified is True
    assert lineage[-3].lineage_type.value == "P8T_PROMOTION_GATE"


async def test_contract_post_apply_withdraw_is_disputed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await post_apply_withdraw_context_p9q(session, tmp_path)
        evidence, _lineage = build_shadow_activation_readiness_evidence(
            ctx.stored_arm,
            ctx.stored_authorization,
            ctx.live_lineage,
            evaluated_at=P9Q_NOW,
            generated_at=P9Q_NOW,
        )

    assert evidence.authorization_valid_at_apply is True
    assert evidence.authorization_revoked_after_apply is True
    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"


async def test_contract_rejects_mutated_false_flag(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        mutated = evidence.model_copy(update={"shadow_activated": True})
        with pytest.raises(ShadowActivationReadinessContractError):
            assert_shadow_activation_readiness_persistable(mutated)


async def test_assert_ready_candidate_rejects_disputed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await post_apply_withdraw_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
            ShadowActivationReadinessRepository,
        )

        stored = await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        with pytest.raises(ShadowActivationReadinessContractError):
            assert_shadow_activation_ready_candidate(stored)


async def test_assert_ready_candidate_accepts_clean_stored(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
            ShadowActivationReadinessRepository,
        )

        stored = await ShadowActivationReadinessRepository(
            session
        ).get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        assert_shadow_activation_ready_candidate(stored)
