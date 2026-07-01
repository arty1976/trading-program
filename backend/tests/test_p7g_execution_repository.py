from __future__ import annotations

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from backend.db.models.kis_virtual_batch_execution import (
    KisVirtualBatchExecutionPlanItemRecord,
    KisVirtualBatchExecutionPlanRecord,
    KisVirtualBatchPaperRunItemRecord,
    KisVirtualBatchPaperRunRecord,
)
from backend.portfolio.kis_virtual_batch_execution_repository import (
    VirtualBatchExecutionRepository,
    VirtualBatchExecutionRepositoryError,
)
from backend.tests.p7g_fixtures import P7G_NOW, completed_run, execution_plan


@pytest.mark.asyncio
async def test_record_plan_and_run_preserves_items(p7g_database):
    plan = execution_plan()
    run = completed_run()
    async with p7g_database["factory"]() as session:
        repository = VirtualBatchExecutionRepository(session)
        receipt = await repository.record_plan(plan, now=P7G_NOW)
        stored_run = await repository.record_run(run, now=P7G_NOW)
        await session.commit()
        loaded_plan = await repository.get_plan(plan.execution_plan_id)
        loaded_run = await repository.get_run(run.paper_run_id)
        plan_items = await session.scalar(
            select(func.count()).select_from(KisVirtualBatchExecutionPlanItemRecord)
        )
        run_items = await session.scalar(
            select(func.count()).select_from(KisVirtualBatchPaperRunItemRecord)
        )
    assert receipt.stored is True
    assert stored_run is True
    assert plan_items == plan.item_count
    assert run_items == plan.item_count
    assert [item.planned_order_ref for item in loaded_plan.ordered_items] == [
        item.planned_order_ref for item in plan.ordered_items
    ]
    assert loaded_run.output_fingerprint == run.output_fingerprint


@pytest.mark.asyncio
async def test_same_plan_and_run_are_idempotent(p7g_database):
    plan = execution_plan()
    run = completed_run()
    async with p7g_database["factory"]() as session:
        repository = VirtualBatchExecutionRepository(session)
        await repository.record_plan(plan, now=P7G_NOW)
        await repository.record_run(run, now=P7G_NOW)
        await session.commit()
        receipt = await repository.record_plan(plan, now=P7G_NOW)
        run_stored = await repository.record_run(run, now=P7G_NOW)
        await session.commit()
        plan_count = await session.scalar(
            select(func.count()).select_from(KisVirtualBatchExecutionPlanRecord)
        )
        run_count = await session.scalar(
            select(func.count()).select_from(KisVirtualBatchPaperRunRecord)
        )
    assert receipt.idempotent is True
    assert run_stored is False
    assert (plan_count, run_count) == (1, 1)


@pytest.mark.asyncio
async def test_same_plan_id_different_fingerprint_fails(p7g_database):
    plan = execution_plan()
    async with p7g_database["factory"]() as session:
        repository = VirtualBatchExecutionRepository(session)
        await repository.record_plan(plan, now=P7G_NOW)
        await session.execute(
            update(KisVirtualBatchExecutionPlanRecord)
            .where(KisVirtualBatchExecutionPlanRecord.execution_plan_id == plan.execution_plan_id)
            .values(plan_fingerprint="f" * 64, output_fingerprint="f" * 64)
        )
        await session.commit()
        with pytest.raises(VirtualBatchExecutionRepositoryError, match="FINGERPRINT_CONFLICT"):
            await repository.record_plan(plan, now=P7G_NOW)


@pytest.mark.asyncio
async def test_database_rejects_true_submission_flag(p7g_database):
    plan = execution_plan()
    async with p7g_database["factory"]() as session:
        repository = VirtualBatchExecutionRepository(session)
        await repository.record_plan(plan, now=P7G_NOW)
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisVirtualBatchExecutionPlanRecord)
                .where(KisVirtualBatchExecutionPlanRecord.execution_plan_id == plan.execution_plan_id)
                .values(submitted=True)
            )
