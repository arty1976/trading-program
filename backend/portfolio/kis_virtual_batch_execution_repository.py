"""Async append-only P7G execution-plan and paper-run repository."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_batch_execution import (
    KisVirtualBatchExecutionPlanItemRecord as PlanItemRow,
    KisVirtualBatchExecutionPlanRecord as PlanRow,
    KisVirtualBatchPaperRunItemRecord as RunItemRow,
    KisVirtualBatchPaperRunRecord as RunRow,
)
from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_batch_execution_models import KisVirtualBatchExecutionPlan
from backend.portfolio.kis_virtual_batch_execution_persistence_contracts import (
    assert_execution_plan_persistable,
    assert_paper_run_persistable,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchExecutionPlanPersistenceReceipt,
    KisVirtualBatchPaperRun,
)


class VirtualBatchExecutionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P7G evidence."""


class VirtualBatchExecutionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_plan(
        self, plan: KisVirtualBatchExecutionPlan, *, now: datetime
    ) -> BatchExecutionPlanPersistenceReceipt:
        self._aware(now)
        assert_execution_plan_persistable(plan)
        existing = await self._plan_row(plan.execution_plan_id)
        if existing is not None:
            if existing.output_fingerprint != plan.output_fingerprint:
                raise VirtualBatchExecutionRepositoryError("P7G_PLAN_FINGERPRINT_CONFLICT")
            await self.get_plan(plan.execution_plan_id)
            return BatchExecutionPlanPersistenceReceipt(
                execution_plan_id=plan.execution_plan_id,
                output_fingerprint=plan.output_fingerprint,
                item_count=plan.item_count,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            PlanRow(
                execution_plan_id=plan.execution_plan_id,
                status=plan.status,
                batch_id=plan.batch_id,
                batch_fingerprint=plan.batch_output_fingerprint,
                paper_session_id=plan.paper_session_id,
                rollback_policy=plan.rollback_policy.value,
                item_count=plan.item_count,
                plan_fingerprint=plan.output_fingerprint,
                replay_fingerprint=plan.replay_fingerprint,
                output_fingerprint=plan.output_fingerprint,
                plan_evidence_json=plan.model_dump(mode="json"),
                submitted=plan.submitted,
                order_endpoint_called=plan.order_endpoint_called,
                signing_endpoint_called=plan.signing_endpoint_called,
                cash_order_endpoint_called=plan.cash_order_endpoint_called,
                oms_submit_attempted=plan.oms_submit_attempted,
                live_auto_enabled=plan.live_auto_enabled,
                kis_real_order_enabled=plan.kis_real_order_enabled,
                created_at=now,
            )
        )
        await self.session.flush()
        for item in plan.ordered_items:
            self.session.add(
                PlanItemRow(
                    execution_plan_id=plan.execution_plan_id,
                    item_index=item.execution_index,
                    planned_order_ref=item.planned_order_ref,
                    client_intent_ref=item.client_intent_ref,
                    symbol=item.symbol,
                    side=item.side,
                    quantity=item.quantity,
                    limit_price_krw=item.limit_price_krw,
                    planned_notional_krw=item.notional_krw,
                    on_failure=item.on_failure.value,
                    item_fingerprint=paper_fingerprint(item),
                    item_evidence_json=item.model_dump(mode="json"),
                    created_at=now,
                )
            )
        await self.session.flush()
        return BatchExecutionPlanPersistenceReceipt(
            execution_plan_id=plan.execution_plan_id,
            output_fingerprint=plan.output_fingerprint,
            item_count=plan.item_count,
            stored=True,
            idempotent=False,
        )

    async def get_plan(self, execution_plan_id: str) -> KisVirtualBatchExecutionPlan | None:
        row = await self._plan_row(execution_plan_id)
        if row is None:
            return None
        item_rows = (
            await self.session.execute(
                select(PlanItemRow)
                .where(PlanItemRow.execution_plan_id == execution_plan_id)
                .order_by(PlanItemRow.item_index)
            )
        ).scalars().all()
        try:
            plan = KisVirtualBatchExecutionPlan.model_validate(row.plan_evidence_json)
            if len(item_rows) != row.item_count or plan.item_count != row.item_count:
                raise ValueError("plan item count mismatch")
            if row.plan_fingerprint != plan.output_fingerprint or row.output_fingerprint != plan.output_fingerprint:
                raise ValueError("plan fingerprint mismatch")
            if row.replay_fingerprint != plan.replay_fingerprint:
                raise ValueError("plan replay mismatch")
            for expected, item in zip(item_rows, plan.ordered_items, strict=True):
                if not (
                    expected.item_index == item.execution_index
                    and expected.planned_order_ref == item.planned_order_ref
                    and expected.client_intent_ref == item.client_intent_ref
                    and expected.symbol == item.symbol
                    and expected.side == item.side
                    and expected.quantity == item.quantity
                    and expected.limit_price_krw == item.limit_price_krw
                    and expected.planned_notional_krw == item.notional_krw
                    and expected.on_failure == item.on_failure.value
                    and expected.item_fingerprint == paper_fingerprint(item)
                ):
                    raise ValueError("plan item mismatch")
            assert_execution_plan_persistable(plan)
            return plan
        except Exception as exc:
            raise VirtualBatchExecutionRepositoryError("P7G_PLAN_REPLAY_MISMATCH") from exc

    async def record_run(
        self, run: KisVirtualBatchPaperRun, *, now: datetime
    ) -> bool:
        self._aware(now)
        plan = await self.get_plan(run.execution_plan_id)
        if plan is None:
            raise VirtualBatchExecutionRepositoryError("P7G_PLAN_NOT_FOUND")
        assert_paper_run_persistable(plan, run)
        existing = await self._run_row(run.paper_run_id)
        if existing is not None:
            if existing.output_fingerprint != run.output_fingerprint:
                raise VirtualBatchExecutionRepositoryError("P7G_RUN_FINGERPRINT_CONFLICT")
            await self.get_run(run.paper_run_id)
            return False
        self.session.add(
            RunRow(
                paper_run_id=run.paper_run_id,
                execution_plan_id=run.execution_plan_id,
                paper_session_id=run.paper_session_id,
                status=run.status.value,
                rollback_policy=run.rollback_policy.value,
                executed_count=run.executed_count,
                failed_count=run.failed_count,
                skipped_count=run.skipped_count,
                total_cash_impact_krw=run.total_cash_impact_krw,
                total_position_delta_json=run.total_position_delta,
                ledger_fingerprint=run.ledger_fingerprint,
                replay_fingerprint=run.replay_fingerprint,
                reason_codes_json=run.reason_codes,
                output_fingerprint=run.output_fingerprint,
                run_evidence_json=run.model_dump(mode="json"),
                created_at=now,
            )
        )
        await self.session.flush()
        for item in run.items:
            self.session.add(
                RunItemRow(
                    paper_run_id=run.paper_run_id,
                    item_index=item.item_index,
                    planned_order_ref=item.planned_order_ref,
                    paper_order_id=item.paper_order_id,
                    simulated_fill_id=item.simulated_fill_id,
                    status=item.status.value,
                    cash_impact_krw=item.cash_impact_krw,
                    position_delta_quantity=item.position_delta_quantity,
                    item_fingerprint=item.item_fingerprint,
                    created_at=now,
                )
            )
        await self.session.flush()
        return True

    async def get_run(self, paper_run_id: str) -> KisVirtualBatchPaperRun | None:
        row = await self._run_row(paper_run_id)
        if row is None:
            return None
        plan = await self.get_plan(row.execution_plan_id)
        item_rows = (
            await self.session.execute(
                select(RunItemRow)
                .where(RunItemRow.paper_run_id == paper_run_id)
                .order_by(RunItemRow.item_index)
            )
        ).scalars().all()
        try:
            run = KisVirtualBatchPaperRun.model_validate(row.run_evidence_json)
            if len(item_rows) != len(run.items):
                raise ValueError("run item count mismatch")
            if not (
                row.output_fingerprint == run.output_fingerprint
                and row.ledger_fingerprint == run.ledger_fingerprint
                and row.replay_fingerprint == run.replay_fingerprint
                and row.total_cash_impact_krw == run.total_cash_impact_krw
                and dict(row.total_position_delta_json) == run.total_position_delta
            ):
                raise ValueError("run summary mismatch")
            for expected, item in zip(item_rows, run.items, strict=True):
                if not (
                    expected.item_index == item.item_index
                    and expected.planned_order_ref == item.planned_order_ref
                    and expected.paper_order_id == item.paper_order_id
                    and expected.simulated_fill_id == item.simulated_fill_id
                    and expected.status == item.status.value
                    and expected.cash_impact_krw == item.cash_impact_krw
                    and expected.position_delta_quantity == item.position_delta_quantity
                    and expected.item_fingerprint == item.item_fingerprint
                ):
                    raise ValueError("run item mismatch")
            assert_paper_run_persistable(plan, run)
            return run
        except Exception as exc:
            raise VirtualBatchExecutionRepositoryError("P7G_RUN_REPLAY_MISMATCH") from exc

    async def _plan_row(self, execution_plan_id: str) -> PlanRow | None:
        return await self.session.scalar(select(PlanRow).where(PlanRow.execution_plan_id == execution_plan_id))

    async def _run_row(self, paper_run_id: str) -> RunRow | None:
        return await self.session.scalar(select(RunRow).where(RunRow.paper_run_id == paper_run_id))

    @staticmethod
    def _aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualBatchExecutionRepositoryError("P7G_TIME_NOT_AWARE")
