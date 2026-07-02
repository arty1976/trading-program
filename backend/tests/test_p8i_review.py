from __future__ import annotations

import pytest

from backend.backtest.persistence_models import WalkForwardPersistenceStatus
from backend.backtest.persistence_repository import (
    BacktestPersistenceRepositoryError,
    WalkForwardRepository,
)
from backend.tests.p8i_fixtures import P8I_NOW, fragile_evidence, robust_evidence


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_states(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        assert (
            await repository.get_evidence(evidence.walkforward_id)
        ).evidence_status is WalkForwardPersistenceStatus.NOT_READY
        await repository.record_review(
            evidence.walkforward_id,
            operator_name="alice",
            decision="APPROVED",
            reason="robust across all windows",
            now=P8I_NOW,
        )
        assert (
            await repository.get_evidence(evidence.walkforward_id)
        ).evidence_status is WalkForwardPersistenceStatus.PROMOTION_CANDIDATE
        await repository.record_review(
            evidence.walkforward_id,
            operator_name="bob",
            decision="REJECTED",
            reason="want more out-of-sample coverage",
            now=P8I_NOW,
        )
        assert (
            await repository.get_evidence(evidence.walkforward_id)
        ).evidence_status is WalkForwardPersistenceStatus.FAIL


@pytest.mark.asyncio
async def test_fragile_evidence_cannot_be_approved(p8i_database):
    evidence = fragile_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        with pytest.raises(
            BacktestPersistenceRepositoryError, match="NOT_APPROVAL_CANDIDATE"
        ):
            await repository.record_review(
                evidence.walkforward_id,
                operator_name="alice",
                decision="APPROVED",
                reason="cannot promote a fragile strategy",
                now=P8I_NOW,
            )


@pytest.mark.asyncio
async def test_review_is_idempotent(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        first = await repository.record_review(
            evidence.walkforward_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P8I_NOW,
        )
        second = await repository.record_review(
            evidence.walkforward_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P8I_NOW,
        )
        reviews = await repository.list_reviews(evidence.walkforward_id)
    assert first == second
    assert len(reviews) == 1
