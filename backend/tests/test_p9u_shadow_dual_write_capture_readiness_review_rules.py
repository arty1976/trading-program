"""P9U review rules: ACK leaves READY, DISPUTE wins, blocked stays blocked."""

from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    ShadowDualWriteCaptureReadinessReviewDecision,
    ShadowDualWriteCaptureReadinessStatus,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_repository import (
    ShadowDualWriteCaptureReadinessRepository,
    ShadowDualWriteCaptureReadinessRepositoryError,
)
from backend.tests.p9u_fixtures import (
    OPERATOR_PRINCIPAL,
    P9U_NOW,
    blocked_context_p9u,
    build_and_record_p9u,
    get_p9u,
    ready_context_p9u,
)

pytestmark = pytest.mark.asyncio

READY = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
BLOCKED = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_BLOCKED
DISPUTED = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_DISPUTED
ACK = ShadowDualWriteCaptureReadinessReviewDecision.ACK
DISPUTE = ShadowDualWriteCaptureReadinessReviewDecision.DISPUTE


async def _record_review(session, ctx, evidence, decision, *, reason, now):
    return await ShadowDualWriteCaptureReadinessRepository(
        session
    ).record_shadow_dual_write_capture_readiness_review(
        evidence.readiness_id,
        operator_principal_id=OPERATOR_PRINCIPAL,
        decision=decision,
        reason=reason,
        now=now,
        live_activation_lineage=ctx.live_lineage,
        prerequisites=ctx.prerequisites,
    )


async def test_ack_leaves_ready_unchanged(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        await _record_review(session, ctx, evidence, ACK, reason="looks good", now=P9U_NOW)
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    assert stored.evidence_status is READY


async def test_dispute_makes_disputed(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        await _record_review(
            session, ctx, evidence, DISPUTE, reason="hold for review", now=P9U_NOW
        )
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    assert stored.evidence_status is DISPUTED


async def test_dispute_wins_over_ack(p9u_database, tmp_path):
    from datetime import timedelta

    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        await _record_review(session, ctx, evidence, ACK, reason="ok", now=P9U_NOW)
        await _record_review(
            session, ctx, evidence, DISPUTE, reason="wait",
            now=P9U_NOW + timedelta(minutes=1),
        )
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    assert stored.evidence_status is DISPUTED


async def test_dispute_cannot_make_blocked_ready(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await blocked_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        assert evidence.readiness_status is BLOCKED
        # An ACK on a blocked readiness keeps it blocked.
        await ShadowDualWriteCaptureReadinessRepository(
            session
        ).record_shadow_dual_write_capture_readiness_review(
            evidence.readiness_id,
            operator_principal_id=OPERATOR_PRINCIPAL,
            decision=ACK,
            reason="ack anyway",
            now=P9U_NOW,
            live_activation_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    assert stored.evidence_status is BLOCKED


async def test_identical_review_is_idempotent(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        first = await _record_review(
            session, ctx, evidence, ACK, reason="same", now=P9U_NOW
        )
        second = await _record_review(
            session, ctx, evidence, ACK, reason="same", now=P9U_NOW
        )
    assert first.review_id == second.review_id


async def test_conflicting_review_fails(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        await _record_review(session, ctx, evidence, ACK, reason="first", now=P9U_NOW)
        with pytest.raises(ShadowDualWriteCaptureReadinessRepositoryError):
            await _record_review(
                session, ctx, evidence, ACK, reason="different reason", now=P9U_NOW
            )
