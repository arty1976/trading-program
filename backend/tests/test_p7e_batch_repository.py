from __future__ import annotations

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from backend.db.models.kis_virtual_order_batch import (
    KisVirtualOrderBatchItemRecord,
    KisVirtualOrderBatchRecord,
)
from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    VirtualOrderBatchPersistenceContractError,
)
from backend.portfolio.kis_virtual_order_batch_repository import (
    VirtualOrderBatchRepository,
    VirtualOrderBatchRepositoryError,
)
from backend.tests.p7e_fixtures import P7E_NOW, direct_batch


@pytest.mark.asyncio
async def test_record_stores_batch_and_items(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        receipt = await repo.record_batch(batch, now=P7E_NOW)
        await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=P7E_NOW)
        item_count = await session.scalar(select(func.count()).select_from(KisVirtualOrderBatchItemRecord))
    assert receipt.stored is True
    assert item_count == len(batch.items)
    assert stored.batch.output_fingerprint == batch.output_fingerprint
    assert stored.replay_audit.status.value == "PASS"


@pytest.mark.asyncio
async def test_same_id_and_fingerprint_is_idempotent(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await session.commit()
        second = await repo.record_batch(batch, now=P7E_NOW)
        await session.commit()
        count = await session.scalar(select(func.count()).select_from(KisVirtualOrderBatchRecord))
    assert second.idempotent is True
    assert second.stored is False
    assert count == 1


@pytest.mark.asyncio
async def test_same_id_different_fingerprint_fails(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await session.execute(
            update(KisVirtualOrderBatchRecord)
            .where(KisVirtualOrderBatchRecord.batch_id == batch.batch_id)
            .values(output_fingerprint="f" * 64)
        )
        await session.commit()
        with pytest.raises(VirtualOrderBatchRepositoryError, match="FINGERPRINT_CONFLICT"):
            await repo.record_batch(batch, now=P7E_NOW)


@pytest.mark.asyncio
async def test_true_submitted_flag_rejected_by_db(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisVirtualOrderBatchRecord)
                .where(KisVirtualOrderBatchRecord.batch_id == batch.batch_id)
                .values(submitted=True)
            )


@pytest.mark.asyncio
async def test_impact_replay_mismatch_rejected_before_storage(p7e_database):
    batch = direct_batch()
    unsafe_impact = batch.impact.model_copy(update={"replay_fingerprint": "f" * 64})
    unsafe = batch.model_copy(update={"impact": unsafe_impact})
    async with p7e_database["factory"]() as session:
        with pytest.raises(VirtualOrderBatchPersistenceContractError):
            await VirtualOrderBatchRepository(session).record_batch(unsafe, now=P7E_NOW)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field",
    [
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    ],
)
async def test_true_execution_flags_rejected_before_storage(p7e_database, field):
    unsafe = direct_batch().model_copy(update={field: True})
    async with p7e_database["factory"]() as session:
        with pytest.raises(VirtualOrderBatchPersistenceContractError):
            await VirtualOrderBatchRepository(session).record_batch(unsafe, now=P7E_NOW)


@pytest.mark.asyncio
async def test_item_tamper_fails_replay_audit(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await session.execute(
            update(KisVirtualOrderBatchItemRecord)
            .where(KisVirtualOrderBatchItemRecord.batch_id == batch.batch_id)
            .values(quantity=99)
        )
        await session.commit()
        with pytest.raises(VirtualOrderBatchRepositoryError, match="REPLAY_FINGERPRINT_MISMATCH"):
            await repo.get_batch(batch.batch_id, now=P7E_NOW)
