from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    VirtualOrderBatchPersistenceContractError,
    assert_persisted_batch_downstream_ready,
    evaluate_persisted_batch_readiness,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchPersistenceReadiness,
)
from backend.portfolio.kis_virtual_order_batch_repository import (
    VirtualOrderBatchRepository,
)
from backend.portfolio.kis_virtual_order_batch_review import submit_batch_review
from backend.tests.p7e_fixtures import (
    P7E_NOW,
    approved_source_batch,
    direct_batch,
)


@pytest.mark.asyncio
async def test_missing_review_is_not_ready(p7e_database):
    async with p7e_database["factory"]() as session:
        batch = await approved_source_batch(session)
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=P7E_NOW)
    assert evaluate_persisted_batch_readiness(stored) is BatchPersistenceReadiness.NOT_READY


@pytest.mark.asyncio
async def test_p7c_approved_source_plus_p7e_approval_is_ready(p7e_database):
    async with p7e_database["factory"]() as session:
        batch = await approved_source_batch(session)
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await submit_batch_review(
            repo,
            batch_id=batch.batch_id,
            operator_name="p7e-operator",
            decision="APPROVED",
            reason="batch replay checked",
            now=P7E_NOW,
        )
        await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=P7E_NOW)
    assert evaluate_persisted_batch_readiness(stored) is BatchPersistenceReadiness.READY
    assert_persisted_batch_downstream_ready(stored)


@pytest.mark.asyncio
async def test_p7a_direct_approved_is_review_only(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await submit_batch_review(
            repo,
            batch_id=batch.batch_id,
            operator_name="operator",
            decision="APPROVED",
            reason="review only",
            now=P7E_NOW,
        )
        await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=P7E_NOW)
    assert evaluate_persisted_batch_readiness(stored) is BatchPersistenceReadiness.REVIEW_ONLY
    with pytest.raises(VirtualOrderBatchPersistenceContractError):
        assert_persisted_batch_downstream_ready(stored)


@pytest.mark.asyncio
async def test_rejected_review_is_fail(p7e_database):
    async with p7e_database["factory"]() as session:
        batch = await approved_source_batch(session)
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await submit_batch_review(
            repo,
            batch_id=batch.batch_id,
            operator_name="operator",
            decision="REJECTED",
            reason="do not promote",
            now=P7E_NOW,
        )
        await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=P7E_NOW)
    assert evaluate_persisted_batch_readiness(stored) is BatchPersistenceReadiness.FAIL
