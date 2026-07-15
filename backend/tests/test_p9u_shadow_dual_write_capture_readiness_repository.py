"""P9U repository: persistence, replay parity, and live-P8U-driven status derivation."""

from __future__ import annotations

import pytest

from backend.db.models.kis_shadow_dual_write_capture_readiness import (
    KisShadowDualWriteCaptureReadinessLineageRecord as LineageRow,
    KisShadowDualWriteCaptureReadinessRecord as ReadinessRow,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    ShadowDualWriteCaptureReadinessStatus,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_repository import (
    ShadowDualWriteCaptureReadinessRepository,
    ShadowDualWriteCaptureReadinessRepositoryError,
)
from backend.tests.p9u_fixtures import (
    P9U_NOW,
    blocked_context_p9u,
    build_and_record_p9u,
    extend_live_lineage,
    get_p9u,
    ready_context_p9u,
)

pytestmark = pytest.mark.asyncio


READY = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
BLOCKED = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_BLOCKED
DISPUTED = ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_DISPUTED
REQUEST_ROLLBACK = RankingActivationAction.REQUEST_ROLLBACK


async def test_ready_candidate_persists_and_replays(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, lineage, receipt = await build_and_record_p9u(session, ctx)
        assert receipt.stored is True
        assert receipt.idempotent is False
        assert evidence.readiness_status is READY
        assert evidence.capture_readiness_candidate is True
        assert evidence.network_calls == 0

        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
        assert stored is not None
        assert stored.evidence_status is READY
        assert stored.evidence.output_fingerprint == evidence.output_fingerprint
        assert stored.evidence.observed_activation_state.value == "SHADOW_ACTIVE"
        assert stored.evidence.observed_output_mode.value == "DUAL_WRITE_SHADOW"
        assert stored.source_close_status == "SHADOW_ACTIVATION_TRANSITION_CLOSED"


async def test_record_is_idempotent(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, lineage, _ = await build_and_record_p9u(session, ctx)
        again = await ShadowDualWriteCaptureReadinessRepository(
            session
        ).record_shadow_dual_write_capture_readiness(
            evidence, lineage=lineage, now=P9U_NOW
        )
        assert again.stored is False
        assert again.idempotent is True
        count = len((await session.execute(_all_rows())).scalars().all())
        assert count == 1


async def test_get_missing_returns_none(p9u_database):
    async with p9u_database["factory"]() as session:
        stored = await ShadowDualWriteCaptureReadinessRepository(
            session
        ).get_shadow_dual_write_capture_readiness("DCRE-" + "0" * 24, now=P9U_NOW)
        assert stored is None


async def test_live_request_rollback_blocks(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        # Live journal legitimately advanced past SHADOW_ACTIVE.
        descended = extend_live_lineage(ctx.p9t_ctx, [REQUEST_ROLLBACK], now=P9U_NOW)
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=descended,
            prerequisites=ctx.prerequisites,
        )
        assert stored.evidence_status is BLOCKED


async def test_live_missing_blocks(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=None,
            prerequisites=ctx.prerequisites,
        )
        assert stored.evidence_status is BLOCKED


async def test_live_fork_blocks(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        forked = list(ctx.live_lineage)[:-1]  # drop the applied CRAT -> shorter chain
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=forked,
            prerequisites=ctx.prerequisites,
        )
        assert stored.evidence_status is BLOCKED


async def test_blocked_source_blocks(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await blocked_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        assert evidence.readiness_status is BLOCKED
        assert evidence.capture_readiness_candidate is False


async def test_conflicting_fingerprint_fails(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, lineage, _ = await build_and_record_p9u(session, ctx)
        row = await session.get(ReadinessRow, 1)
        row.output_fingerprint = "f" * 64  # stored fingerprint no longer matches
        await session.flush()
        with pytest.raises(ShadowDualWriteCaptureReadinessRepositoryError):
            await ShadowDualWriteCaptureReadinessRepository(
                session
            ).record_shadow_dual_write_capture_readiness(
                evidence, lineage=lineage, now=P9U_NOW
            )


async def test_evidence_column_tamper_detected(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        row = await session.get(ReadinessRow, 1)
        # A column outside the READY CHECK, so the tamper is caught by replay parity,
        # not by the DB constraint.
        row.governance_proof_fingerprint = "a" * 64
        await session.flush()
        with pytest.raises(ShadowDualWriteCaptureReadinessRepositoryError):
            await get_p9u(
                session, evidence.readiness_id, live_lineage=ctx.live_lineage,
                prerequisites=ctx.prerequisites,
            )


async def test_lineage_tamper_detected(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        row = (await session.execute(_all_lineage())).scalars().first()
        row.lineage_id = "SATE-" + "0" * 24
        await session.flush()
        with pytest.raises(ShadowDualWriteCaptureReadinessRepositoryError):
            await get_p9u(
                session, evidence.readiness_id, live_lineage=ctx.live_lineage,
                prerequisites=ctx.prerequisites,
            )


def _all_rows():
    from sqlalchemy import select

    return select(ReadinessRow)


def _all_lineage():
    from sqlalchemy import select

    return select(LineageRow).order_by(LineageRow.sequence_index)
