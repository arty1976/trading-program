from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_virtual_pretrade_risk import (
    KisVirtualPretradeRiskCandidateRecord,
    KisVirtualPretradeRiskCheckResultRecord,
    KisVirtualPretradeRiskEvaluationRecord,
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
async def test_record_and_replay_evaluation(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        receipt = await repository.record_evaluation(evidence, now=P8F_NOW)
        await session.commit()
        stored = await repository.get_evaluation(evidence.pretrade_risk_id)
    assert receipt.stored is True
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert len(stored.evidence.candidates) == 1
    assert stored.evidence.order_submission_allowed is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "factory", [pass_evaluation, reject_evaluation, fail_evaluation]
)
async def test_all_source_statuses_are_storable(p8f_database, factory):
    evidence = factory()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        stored = await repository.get_evaluation(evidence.pretrade_risk_id)
    assert stored is not None
    assert stored.evidence.status.value == factory().status.value


@pytest.mark.asyncio
async def test_same_evaluation_and_fingerprint_is_idempotent(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        await session.commit()
        receipt = await repository.record_evaluation(evidence, now=P8F_NOW)
    assert receipt.idempotent is True
    assert receipt.stored is False


@pytest.mark.asyncio
async def test_same_evaluation_id_different_fingerprint_fails(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        await session.commit()
        await session.execute(
            update(KisVirtualPretradeRiskEvaluationRecord).values(
                output_fingerprint="f" * 64
            )
        )
        await session.commit()
        with pytest.raises(
            VirtualPretradeRiskRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            await repository.record_evaluation(evidence, now=P8F_NOW)


@pytest.mark.asyncio
async def test_candidate_row_tamper_fails_replay(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        await session.commit()
        row = await session.scalar(select(KisVirtualPretradeRiskCandidateRecord))
        row.notional_krw = "999"
        await session.commit()
        with pytest.raises(
            VirtualPretradeRiskRepositoryError, match="REPLAY_MISMATCH"
        ):
            await repository.get_evaluation(evidence.pretrade_risk_id)


@pytest.mark.asyncio
async def test_check_row_tamper_fails_replay(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        await session.commit()
        row = await session.scalar(select(KisVirtualPretradeRiskCheckResultRecord))
        row.passed = not row.passed
        await session.commit()
        with pytest.raises(
            VirtualPretradeRiskRepositoryError, match="REPLAY_MISMATCH"
        ):
            await repository.get_evaluation(evidence.pretrade_risk_id)
