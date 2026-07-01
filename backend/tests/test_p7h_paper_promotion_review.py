from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)
from backend.portfolio.kis_virtual_paper_promotion_repository import (
    VirtualPaperPromotionRepository,
    VirtualPaperPromotionRepositoryError,
)
from backend.portfolio.kis_virtual_paper_promotion_review import (
    VirtualPaperPromotionReviewError,
    submit_paper_run_review,
    summarize_paper_run_reviews,
)
from backend.tests.p7h_fixtures import P7H_NOW, store_source


@pytest.mark.asyncio
async def test_approved_review_makes_completed_run_ready(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        review = await submit_paper_run_review(
            repository,
            paper_run_id=run.paper_run_id,
            operator_name="alice",
            decision="approved",
            reason="reconciliation reviewed",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        reviews = await repository.list_reviews(run.paper_run_id)
    assert review.decision.value == "APPROVED"
    assert evidence.status is PaperRunPromotionStatus.READY
    assert summarize_paper_run_reviews(evidence, reviews)["approved_count"] == 1


@pytest.mark.asyncio
async def test_rejected_review_is_fail_even_with_approval(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        for operator, decision in (("alice", "APPROVED"), ("bob", "REJECTED")):
            await submit_paper_run_review(
                repository,
                paper_run_id=run.paper_run_id,
                operator_name=operator,
                decision=decision,
                reason="independent operator review",
                now=P7H_NOW,
            )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
    assert evidence.status is PaperRunPromotionStatus.FAIL


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operator,decision,reason",
    [
        ("", "APPROVED", "ok"),
        ("alice", "INVALID", "ok"),
        ("alice", "APPROVED", ""),
    ],
)
async def test_invalid_review_request_fails(p7h_database, operator, decision, reason):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        with pytest.raises(VirtualPaperPromotionReviewError):
            await submit_paper_run_review(
                repository,
                paper_run_id=run.paper_run_id,
                operator_name=operator,
                decision=decision,
                reason=reason,
                now=P7H_NOW,
            )


@pytest.mark.asyncio
async def test_persisted_promotion_seals_reviews(p7h_database):
    async with p7h_database["factory"]() as session:
        _, run = await store_source(session)
        repository = VirtualPaperPromotionRepository(session)
        await submit_paper_run_review(
            repository,
            paper_run_id=run.paper_run_id,
            operator_name="alice",
            decision="APPROVED",
            reason="approved",
            now=P7H_NOW,
        )
        evidence = await repository.evaluate(run.paper_run_id, now=P7H_NOW)
        await repository.record_promotion(evidence, now=P7H_NOW)
        with pytest.raises(VirtualPaperPromotionRepositoryError, match="SEALED"):
            await submit_paper_run_review(
                repository,
                paper_run_id=run.paper_run_id,
                operator_name="bob",
                decision="REJECTED",
                reason="late review",
                now=P7H_NOW,
            )
