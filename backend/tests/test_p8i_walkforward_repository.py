from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.backtest.persistence_models import WalkForwardPersistenceStatus
from backend.backtest.persistence_repository import (
    BacktestPersistenceRepositoryError,
    WalkForwardRepository,
)
from backend.db.models.kis_backtest import (
    KisWalkForwardEvidenceRecord,
    KisWalkForwardSensitivityAxisRecord,
    KisWalkForwardSplitRecord,
)
from backend.tests.p8i_fixtures import P8I_NOW, fragile_evidence, robust_evidence


@pytest.mark.asyncio
async def test_record_and_replay_evidence(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        receipt = await repository.record_evidence(evidence, now=P8I_NOW)
        await session.commit()
        stored = await repository.get_evidence(evidence.walkforward_id)
    assert receipt.stored is True
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert stored.evidence_status is WalkForwardPersistenceStatus.NOT_READY
    assert len(stored.evidence.splits) == 3


@pytest.mark.asyncio
async def test_fragile_evidence_is_storable_but_blocked(p8i_database):
    evidence = fragile_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        stored = await repository.get_evidence(evidence.walkforward_id)
    assert stored.evidence_status is WalkForwardPersistenceStatus.FAIL


@pytest.mark.asyncio
async def test_same_id_different_fingerprint_conflicts(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        await session.commit()
        await session.execute(
            update(KisWalkForwardEvidenceRecord).values(output_fingerprint="f" * 64)
        )
        await session.commit()
        with pytest.raises(
            BacktestPersistenceRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            await repository.record_evidence(evidence, now=P8I_NOW)


@pytest.mark.asyncio
async def test_split_row_tamper_fails_replay(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        await session.commit()
        row = await session.scalar(select(KisWalkForwardSplitRecord))
        row.oos_sharpe = "42"
        await session.commit()
        with pytest.raises(
            BacktestPersistenceRepositoryError, match="WALKFORWARD_REPLAY_MISMATCH"
        ):
            await repository.get_evidence(evidence.walkforward_id)


@pytest.mark.asyncio
async def test_axis_row_tamper_fails_replay(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        await session.commit()
        row = await session.scalar(select(KisWalkForwardSensitivityAxisRecord))
        row.fragile = not row.fragile
        await session.commit()
        with pytest.raises(
            BacktestPersistenceRepositoryError, match="WALKFORWARD_REPLAY_MISMATCH"
        ):
            await repository.get_evidence(evidence.walkforward_id)


@pytest.mark.asyncio
async def test_list_evidences_for_config(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        await session.commit()
        found = await repository.list_evidences_for_config(evidence.config_fingerprint)
    assert len(found) == 1
    assert found[0].evidence.walkforward_id == evidence.walkforward_id
