from __future__ import annotations

import pytest

from backend.backtest.factor_adoption_models import FactorComparisonPersistenceStatus
from backend.backtest.factor_adoption_repository import (
    FactorAdoptionRepository,
    FactorAdoptionRepositoryError,
)
from backend.tests.p8l_fixtures import P8L_NOW, improved_evidence, not_improved_evidence


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_status_transitions(p8l_database):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        stored = await repository.get_comparison(evidence.comparison_id)
        assert stored.comparison_status is FactorComparisonPersistenceStatus.NOT_READY

        await repository.record_review(
            evidence.comparison_id,
            operator_name="alice",
            decision="APPROVED",
            reason="evidence verified",
            now=P8L_NOW,
        )
        stored = await repository.get_comparison(evidence.comparison_id)
        assert (
            stored.comparison_status
            is FactorComparisonPersistenceStatus.ADOPTION_CANDIDATE
        )

        await repository.record_review(
            evidence.comparison_id,
            operator_name="bob",
            decision="REJECTED",
            reason="risk concern",
            now=P8L_NOW,
        )
        stored = await repository.get_comparison(evidence.comparison_id)
        assert stored.comparison_status is FactorComparisonPersistenceStatus.FAIL


@pytest.mark.asyncio
async def test_not_improved_cannot_be_approved(p8l_database):
    evidence = not_improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        with pytest.raises(
            FactorAdoptionRepositoryError,
            match="P8L_SOURCE_NOT_APPROVAL_CANDIDATE",
        ):
            await repository.record_review(
                evidence.comparison_id,
                operator_name="alice",
                decision="APPROVED",
                reason="incorrect approval",
                now=P8L_NOW,
            )


@pytest.mark.asyncio
async def test_review_re_request_is_idempotent(p8l_database):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        kwargs = {
            "operator_name": "alice",
            "decision": "APPROVED",
            "reason": "verified",
            "now": P8L_NOW,
        }
        first = await repository.record_review(evidence.comparison_id, **kwargs)
        second = await repository.record_review(evidence.comparison_id, **kwargs)
        assert first == second
        assert len(await repository.list_reviews(evidence.comparison_id)) == 1
