from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_evidence_contracts import (
    KisVirtualEvidenceContractError,
    assert_kis_virtual_evidence_ready,
)
from backend.portfolio.kis_virtual_evidence_models import KisVirtualReadinessOutcome
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)
from backend.portfolio.kis_virtual_operator_review import (
    KisVirtualOperatorReviewError,
    submit_operator_review,
    summarize_operator_reviews,
)
from backend.tests.p6i_fixtures import NOW, build_snapshot, fixture_smoke_result


async def _record(session):
    repo = KisVirtualEvidenceRepository(session)
    smoke = fixture_smoke_result()
    await repo.record_smoke_run(smoke, portfolio_snapshot=build_snapshot(), now=NOW)
    await session.commit()
    return repo, smoke


@pytest.mark.asyncio
async def test_missing_review_is_not_ready(p6i_database):
    async with p6i_database["factory"]() as session:
        repo, smoke = await _record(session)
        stored = await repo.get_smoke_run(smoke.result_id)
    assert summarize_operator_reviews(stored)["readiness_outcome"] == (
        KisVirtualReadinessOutcome.MISSING_REVIEW.value
    )
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_evidence_ready(stored)


@pytest.mark.asyncio
async def test_approved_review_is_ready(p6i_database):
    async with p6i_database["factory"]() as session:
        repo, smoke = await _record(session)
        await submit_operator_review(
            repo,
            smoke_result_id=smoke.result_id,
            operator_name="alice",
            decision="APPROVED",
            reason="verified counts",
            now=NOW,
        )
        await session.commit()
        stored = await repo.get_smoke_run(smoke.result_id)
    assert summarize_operator_reviews(stored)["readiness_outcome"] == (
        KisVirtualReadinessOutcome.READY.value
    )
    assert_kis_virtual_evidence_ready(stored)  # must not raise


@pytest.mark.asyncio
async def test_rejected_review_blocks_readiness(p6i_database):
    async with p6i_database["factory"]() as session:
        repo, smoke = await _record(session)
        await submit_operator_review(
            repo,
            smoke_result_id=smoke.result_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=NOW,
        )
        await submit_operator_review(
            repo,
            smoke_result_id=smoke.result_id,
            operator_name="bob",
            decision="REJECTED",
            reason="needs rerun",
            now=NOW,
        )
        await session.commit()
        stored = await repo.get_smoke_run(smoke.result_id)
    assert summarize_operator_reviews(stored)["readiness_outcome"] == (
        KisVirtualReadinessOutcome.REJECTED.value
    )
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_evidence_ready(stored)


@pytest.mark.asyncio
async def test_invalid_decision_is_rejected(p6i_database):
    async with p6i_database["factory"]() as session:
        repo, smoke = await _record(session)
        with pytest.raises(KisVirtualOperatorReviewError):
            await submit_operator_review(
                repo,
                smoke_result_id=smoke.result_id,
                operator_name="alice",
                decision="MAYBE",
                reason="unsure",
                now=NOW,
            )


@pytest.mark.asyncio
async def test_operator_and_reason_required(p6i_database):
    async with p6i_database["factory"]() as session:
        repo, smoke = await _record(session)
        with pytest.raises(KisVirtualOperatorReviewError):
            await submit_operator_review(
                repo,
                smoke_result_id=smoke.result_id,
                operator_name="   ",
                decision="APPROVED",
                reason="ok",
                now=NOW,
            )
        with pytest.raises(KisVirtualOperatorReviewError):
            await submit_operator_review(
                repo,
                smoke_result_id=smoke.result_id,
                operator_name="alice",
                decision="APPROVED",
                reason="",
                now=NOW,
            )
