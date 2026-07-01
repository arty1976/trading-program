from __future__ import annotations

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from backend.db.models.kis_virtual_paper_promotion import (
    KisVirtualPaperRunPromotionEvidenceRecord,
    KisVirtualPaperRunReviewRecord,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)
from backend.portfolio.kis_virtual_paper_promotion_repository import (
    VirtualPaperPromotionRepository,
    VirtualPaperPromotionRepositoryError,
)
from backend.tests.p7h_fixtures import P7H_NOW, store_source


@pytest.mark.asyncio
async def test_review_and_ready_promotion_persist(p7h_database):
    async with p7h_database["factory"]() as session:
        plan, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        await repository.record_review(
            run.paper_run_id,
            operator_name="alice",
            decision="APPROVED",
            reason="completed and reconciled",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        receipt = await repository.record_promotion(evidence, now=P7H_NOW)
        await session.commit()
        stored = await repository.get_promotion(run.paper_run_id)
        reviews = await session.scalar(
            select(func.count()).select_from(KisVirtualPaperRunReviewRecord)
        )
    assert evidence.status is PaperRunPromotionStatus.READY
    assert receipt.stored is True
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert stored.evidence.execution_plan_id == plan.execution_plan_id
    assert reviews == 1


@pytest.mark.asyncio
async def test_same_paper_run_and_fingerprint_is_idempotent(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        await repository.record_review(
            run.paper_run_id,
            operator_name="alice",
            decision="APPROVED",
            reason="completed and reconciled",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        await repository.record_promotion(evidence, now=P7H_NOW)
        await session.commit()
        receipt = await repository.record_promotion(evidence, now=P7H_NOW)
        count = await session.scalar(
            select(func.count()).select_from(KisVirtualPaperRunPromotionEvidenceRecord)
        )
    assert receipt.idempotent is True
    assert receipt.stored is False
    assert count == 1


@pytest.mark.asyncio
async def test_same_paper_run_different_fingerprint_fails(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        await repository.record_review(
            run.paper_run_id,
            operator_name="alice",
            decision="APPROVED",
            reason="completed and reconciled",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        await repository.record_promotion(evidence, now=P7H_NOW)
        await session.execute(
            update(KisVirtualPaperRunPromotionEvidenceRecord)
            .where(KisVirtualPaperRunPromotionEvidenceRecord.paper_run_id == run.paper_run_id)
            .values(output_fingerprint="f" * 64)
        )
        await session.commit()
        with pytest.raises(VirtualPaperPromotionRepositoryError, match="FINGERPRINT_CONFLICT"):
            await repository.record_promotion(evidence, now=P7H_NOW)


@pytest.mark.asyncio
async def test_not_ready_evidence_is_not_persisted(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        with pytest.raises(VirtualPaperPromotionRepositoryError, match="NOT_READY"):
            await repository.record_promotion(evidence, now=P7H_NOW)


@pytest.mark.asyncio
async def test_database_rejects_true_execution_flag(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        await repository.record_review(
            run.paper_run_id,
            operator_name="alice",
            decision="APPROVED",
            reason="completed and reconciled",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        await repository.record_promotion(evidence, now=P7H_NOW)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisVirtualPaperRunPromotionEvidenceRecord)
                .where(KisVirtualPaperRunPromotionEvidenceRecord.paper_run_id == run.paper_run_id)
                .values(submitted=True)
            )


@pytest.mark.asyncio
async def test_database_rejects_ready_non_completed_evidence(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        await repository.record_review(
            run.paper_run_id,
            operator_name="alice",
            decision="APPROVED",
            reason="completed and reconciled",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        await repository.record_promotion(evidence, now=P7H_NOW)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisVirtualPaperRunPromotionEvidenceRecord)
                .where(KisVirtualPaperRunPromotionEvidenceRecord.paper_run_id == run.paper_run_id)
                .values(paper_run_status="PARTIAL")
            )
