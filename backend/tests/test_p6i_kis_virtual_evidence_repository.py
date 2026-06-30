from __future__ import annotations

import pytest
from sqlalchemy import func, select

from backend.db.models.kis_virtual import KisVirtualReadonlySmokeRun
from backend.portfolio.kis_virtual_evidence_contracts import (
    KisVirtualEvidenceContractError,
)
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
    KisVirtualEvidenceRepositoryError,
)
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlyStatus
from backend.tests.p6f_fixtures import build_batch, no_trade_day, pass_day
from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_models import EvidenceWarning
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness
from backend.portfolio.kis_virtual_readonly_smoke import run_kis_virtual_readonly_smoke
from backend.tests.p6i_fixtures import (
    AS_OF,
    NOW,
    build_snapshot,
    fixture_smoke_result,
    kis_readout,
)
from datetime import date


@pytest.mark.asyncio
async def test_record_stores_smoke_and_state_evidence(p6i_database):
    smoke = fixture_smoke_result()
    snapshot = build_snapshot()
    async with p6i_database["factory"]() as session:
        repo = KisVirtualEvidenceRepository(session)
        receipt = await repo.record_smoke_run(smoke, portfolio_snapshot=snapshot, now=NOW)
        await session.commit()
        assert receipt.stored is True
        assert receipt.idempotent is False
        assert receipt.evidence_id is not None
        stored = await repo.get_smoke_run(smoke.result_id)
    assert stored is not None
    assert stored.status == KisVirtualReadonlyStatus.PASS.value
    assert stored.portfolio_evidence is not None
    assert stored.portfolio_evidence.portfolio_output_fingerprint == snapshot.output_fingerprint
    assert stored.position_count == 1


@pytest.mark.asyncio
async def test_idempotent_same_fingerprint(p6i_database):
    smoke = fixture_smoke_result()
    snapshot = build_snapshot()
    async with p6i_database["factory"]() as session:
        repo = KisVirtualEvidenceRepository(session)
        await repo.record_smoke_run(smoke, portfolio_snapshot=snapshot, now=NOW)
        await session.commit()
        second = await repo.record_smoke_run(smoke, portfolio_snapshot=snapshot, now=NOW)
        await session.commit()
        assert second.stored is False
        assert second.idempotent is True
        count = await session.scalar(
            select(func.count()).select_from(KisVirtualReadonlySmokeRun)
        )
    assert count == 1


@pytest.mark.asyncio
async def test_conflict_different_fingerprint(p6i_database):
    smoke = fixture_smoke_result()
    async with p6i_database["factory"]() as session:
        # Forge a stored row sharing the smoke_result_id but a different fingerprint.
        session.add(
            KisVirtualReadonlySmokeRun(
                smoke_result_id=smoke.result_id,
                readiness_pack_id=smoke.readiness_pack_id,
                readiness_decision_id=smoke.readiness_decision_id,
                status="PASS",
                mode="FIXTURE",
                source="test",
                portfolio_snapshot_id=None,
                portfolio_output_fingerprint=None,
                smoke_output_fingerprint="f" * 64,
                cash_count=0,
                position_count=0,
                pending_order_count=0,
                network_calls=0,
                order_endpoint_called=False,
                signing_endpoint_called=False,
                oms_submit_attempted=False,
                live_auto_enabled=False,
                kis_real_order_enabled=False,
                safe_details_json={},
                created_at=NOW,
            )
        )
        await session.commit()
        repo = KisVirtualEvidenceRepository(session)
        with pytest.raises(KisVirtualEvidenceRepositoryError) as exc:
            await repo.record_smoke_run(smoke, now=NOW)
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


@pytest.mark.asyncio
async def test_record_rejects_blocked_smoke(p6i_database):
    review_required = evaluate_virtual_readiness(
        build_promotion_evidence_pack(
            build_batch(
                [
                    pass_day(date(2026, 6, 22)),
                    no_trade_day(date(2026, 6, 23)),
                    pass_day(date(2026, 6, 24)),
                ]
            ),
            now=NOW,
            warnings=[EvidenceWarning(code="manual_review")],
        ),
        now=NOW,
    )
    blocked = await run_kis_virtual_readonly_smoke(
        readiness=review_required,
        now=NOW,
        as_of_date=AS_OF,
        fixture_readout=kis_readout(),
    )
    assert blocked.status is KisVirtualReadonlyStatus.BLOCKED
    async with p6i_database["factory"]() as session:
        repo = KisVirtualEvidenceRepository(session)
        with pytest.raises(KisVirtualEvidenceContractError):
            await repo.record_smoke_run(blocked, now=NOW)


@pytest.mark.asyncio
async def test_reviews_are_append_only(p6i_database):
    smoke = fixture_smoke_result()
    snapshot = build_snapshot()
    async with p6i_database["factory"]() as session:
        repo = KisVirtualEvidenceRepository(session)
        await repo.record_smoke_run(smoke, portfolio_snapshot=snapshot, now=NOW)
        await repo.record_review(
            smoke.result_id, operator_name="alice", decision="APPROVED", reason="ok", now=NOW
        )
        await repo.record_review(
            smoke.result_id,
            operator_name="bob",
            decision="REJECTED",
            reason="late",
            now=NOW,
        )
        await session.commit()
        stored = await repo.get_smoke_run(smoke.result_id)
    assert len(stored.reviews) == 2
    assert len(stored.approved_reviews()) == 1
    assert len(stored.rejected_reviews()) == 1


@pytest.mark.asyncio
async def test_review_requires_existing_smoke(p6i_database):
    async with p6i_database["factory"]() as session:
        repo = KisVirtualEvidenceRepository(session)
        with pytest.raises(KisVirtualEvidenceRepositoryError):
            await repo.record_review(
                "KVS-" + "a" * 24,
                operator_name="alice",
                decision="APPROVED",
                reason="ok",
                now=NOW,
            )
