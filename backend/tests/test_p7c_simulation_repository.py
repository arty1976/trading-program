from __future__ import annotations

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from backend.db.models.kis_virtual_order_simulation import (
    KisVirtualOrderSimulationReconciliation,
    KisVirtualOrderSimulationRun,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    SimulationReconciliationStatus,
)
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
    VirtualOrderSimulationRepositoryError,
)
from backend.tests.p7c_fixtures import P7C_NOW, simulation_result


@pytest.mark.asyncio
async def test_record_simulation_and_reconciliation(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        receipt = await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    assert receipt.stored is True
    assert receipt.idempotent is False
    assert stored is not None
    assert stored.simulation.output_fingerprint == result.output_fingerprint
    assert stored.reconciliations[0].status is SimulationReconciliationStatus.PASS


@pytest.mark.asyncio
async def test_same_id_and_fingerprint_is_idempotent(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        receipt = await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        run_count = await session.scalar(select(func.count()).select_from(KisVirtualOrderSimulationRun))
        reconciliation_count = await session.scalar(select(func.count()).select_from(KisVirtualOrderSimulationReconciliation))
    assert receipt.idempotent is True
    assert receipt.stored is False
    assert run_count == 1
    assert reconciliation_count == 1


@pytest.mark.asyncio
async def test_same_id_different_fingerprint_fails(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.execute(
            update(KisVirtualOrderSimulationRun)
            .where(KisVirtualOrderSimulationRun.simulation_result_id == result.simulation_id)
            .values(output_fingerprint="f" * 64)
        )
        await session.commit()
        with pytest.raises(VirtualOrderSimulationRepositoryError, match="FINGERPRINT_CONFLICT"):
            await repo.record_simulation(result, now=P7C_NOW)


@pytest.mark.asyncio
async def test_db_rejects_submitted_true(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisVirtualOrderSimulationRun)
                .where(KisVirtualOrderSimulationRun.simulation_result_id == result.simulation_id)
                .values(submitted=True)
            )
            await session.commit()
