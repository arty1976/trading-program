from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)
from backend.tests.p9q_fixtures import (
    P9Q_NOW,
    blocked_p9o_context_p9q,
    clean_context_p9q,
    record_shadow_readiness_p9q,
)


pytestmark = pytest.mark.asyncio


async def test_ack_leaves_ready_candidate_unchanged(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        repo = ShadowActivationReadinessRepository(session)
        await repo.record_shadow_activation_readiness_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        stored = await repo.get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )

    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"
    assert len(stored.reviews) == 1


async def test_dispute_wins_over_ack(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        repo = ShadowActivationReadinessRepository(session)
        await repo.record_shadow_activation_readiness_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        await repo.record_shadow_activation_readiness_review(
            evidence.readiness_id,
            operator_name="bob",
            decision="DISPUTE",
            reason="pause",
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        stored = await repo.get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )

    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_DISPUTED"


async def test_review_cannot_make_blocked_evidence_ready(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await blocked_p9o_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        repo = ShadowActivationReadinessRepository(session)
        await repo.record_shadow_activation_readiness_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        stored = await repo.get_shadow_activation_readiness(
            evidence.readiness_id,
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )

    assert stored.evidence_status.value == "SHADOW_ACTIVATION_READINESS_BLOCKED"


async def test_duplicate_review_is_idempotent(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        repo = ShadowActivationReadinessRepository(session)
        first = await repo.record_shadow_activation_readiness_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )
        second = await repo.record_shadow_activation_readiness_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9Q_NOW,
            live_activation_lineage=ctx.live_lineage,
        )

    assert first == second
