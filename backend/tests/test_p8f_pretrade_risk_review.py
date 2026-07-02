from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    PretradeRiskPersistenceStatus,
)
from backend.portfolio.kis_virtual_pretrade_risk_repository import (
    VirtualPretradeRiskRepository,
    VirtualPretradeRiskRepositoryError,
)
from backend.tests.p8f_fixtures import (
    P8F_NOW,
    fail_evaluation,
    pass_evaluation,
    reject_evaluation,
)


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_review_states(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        assert (
            await repository.get_evaluation(evidence.pretrade_risk_id)
        ).evaluation_status is PretradeRiskPersistenceStatus.NOT_READY
        await repository.record_review(
            evidence.pretrade_risk_id,
            operator_name="alice",
            decision="APPROVED",
            reason="pre-trade risk reviewed",
            now=P8F_NOW,
        )
        assert (
            await repository.get_evaluation(evidence.pretrade_risk_id)
        ).evaluation_status is PretradeRiskPersistenceStatus.EXECUTION_REVIEW_CANDIDATE
        await repository.record_review(
            evidence.pretrade_risk_id,
            operator_name="bob",
            decision="REJECTED",
            reason="reconsider batch sizing",
            now=P8F_NOW,
        )
        assert (
            await repository.get_evaluation(evidence.pretrade_risk_id)
        ).evaluation_status is PretradeRiskPersistenceStatus.FAIL


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", [reject_evaluation, fail_evaluation])
async def test_non_pass_evaluation_cannot_be_approved(p8f_database, factory):
    evidence = factory()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        with pytest.raises(
            VirtualPretradeRiskRepositoryError, match="NOT_APPROVAL_CANDIDATE"
        ):
            await repository.record_review(
                evidence.pretrade_risk_id,
                operator_name="alice",
                decision="APPROVED",
                reason="cannot approve a non-pass evaluation",
                now=P8F_NOW,
            )


@pytest.mark.asyncio
async def test_review_is_idempotent(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        first = await repository.record_review(
            evidence.pretrade_risk_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P8F_NOW,
        )
        second = await repository.record_review(
            evidence.pretrade_risk_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P8F_NOW,
        )
        reviews = await repository.list_reviews(evidence.pretrade_risk_id)
    assert first == second
    assert len(reviews) == 1


@pytest.mark.asyncio
async def test_list_evaluations_for_policy(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        await session.commit()
        found = await repository.list_evaluations_for_policy(evidence.policy_id)
    assert len(found) == 1
    assert found[0].evidence.pretrade_risk_id == evidence.pretrade_risk_id
