from __future__ import annotations

import pytest
from sqlalchemy import func, select, update

from backend.db.models.kis_virtual_multirun_readiness import KisVirtualMultirunReadinessRecord, KisVirtualMultirunReadinessRunRecord
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository, VirtualMultirunRepositoryError
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7j_fixtures import readiness_bundle


@pytest.mark.asyncio
async def test_record_and_replay_readiness_with_run_provenance(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        receipt = await repository.record_readiness(evidence, companions, now=P7I_NOW)
        await session.commit()
        stored = await repository.get_readiness(evidence.readiness_id)
        run_count = await session.scalar(select(func.count()).select_from(KisVirtualMultirunReadinessRunRecord))
    assert receipt.stored is True
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert run_count == 3


@pytest.mark.asyncio
async def test_same_id_and_fingerprint_is_idempotent(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        await session.commit()
        receipt = await repository.record_readiness(evidence, companions, now=P7I_NOW)
    assert receipt.idempotent is True
    assert receipt.stored is False


@pytest.mark.asyncio
async def test_same_id_different_fingerprint_fails(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        await session.commit()
        await session.execute(update(KisVirtualMultirunReadinessRecord).values(output_fingerprint="f" * 64))
        await session.commit()
        with pytest.raises(VirtualMultirunRepositoryError, match="FINGERPRINT_CONFLICT"):
            await repository.record_readiness(evidence, companions, now=P7I_NOW)


@pytest.mark.asyncio
async def test_tampered_metric_companion_fails_replay(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        await session.commit()
        row = await session.scalar(select(KisVirtualMultirunReadinessRunRecord).limit(1))
        row.metric_companion_fingerprint = "f" * 64
        await session.commit()
        with pytest.raises(VirtualMultirunRepositoryError, match="REPLAY_MISMATCH"):
            await repository.get_readiness(evidence.readiness_id)
