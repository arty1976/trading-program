"""Async append-only repository for P7C simulation evidence."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_order_simulation import (
    KisVirtualOrderSimulationReconciliation as ReconciliationRow,
    KisVirtualOrderSimulationReview as ReviewRow,
    KisVirtualOrderSimulationRun as SimulationRunRow,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_contracts import (
    assert_simulation_persistable,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    PersistedVirtualOrderSimulation,
    SimulationReviewDecision,
    StoredVirtualOrderSimulation,
    VirtualOrderSimulationPersistenceReceipt,
    VirtualOrderSimulationReconciliation,
    VirtualOrderSimulationReview,
    simulation_review_fingerprint,
)
from backend.portfolio.kis_virtual_order_simulation_reconciliation import (
    reconcile_virtual_order_simulation,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualOrderSimulationRepositoryError(RuntimeError):
    """Raised when append-only simulation evidence is missing or conflicts."""


class VirtualOrderSimulationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_simulation(
        self,
        result: KisVirtualOrderSimulationResult,
        *,
        now: datetime,
    ) -> VirtualOrderSimulationPersistenceReceipt:
        self._assert_aware(now)
        assert_simulation_persistable(result)
        existing = await self._get_run_row(result.simulation_id)
        idempotent = existing is not None
        if existing is not None:
            if existing.output_fingerprint != result.output_fingerprint:
                raise VirtualOrderSimulationRepositoryError(
                    "P7C_SIMULATION_FINGERPRINT_CONFLICT"
                )
            persisted = self._run_from_row(existing)
        else:
            persisted = self._persisted_from_result(result, created_at=now)
            self.session.add(self._run_to_row(persisted))
            await self.session.flush()

        reconciliation = reconcile_virtual_order_simulation(
            result, persisted, now=now
        )
        await self._record_reconciliation(reconciliation)
        return VirtualOrderSimulationPersistenceReceipt(
            simulation_result_id=result.simulation_id,
            output_fingerprint=result.output_fingerprint,
            reconciliation_id=reconciliation.reconciliation_id,
            stored=not idempotent,
            idempotent=idempotent,
        )

    async def record_review(
        self,
        simulation_result_id: str,
        *,
        operator_name: str,
        decision: SimulationReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> VirtualOrderSimulationReview:
        self._assert_aware(now)
        if await self._get_run_row(simulation_result_id) is None:
            raise VirtualOrderSimulationRepositoryError("P7C_SIMULATION_NOT_FOUND")
        payload = {
            "simulation_result_id": simulation_result_id,
            "operator_name": operator_name.strip(),
            "decision": SimulationReviewDecision(decision).value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        fingerprint = simulation_review_fingerprint(payload)
        review = VirtualOrderSimulationReview(
            review_id="VOV-" + fingerprint[:24],
            output_fingerprint=fingerprint,
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is None:
            self.session.add(
                ReviewRow(
                    review_id=review.review_id,
                    simulation_result_id=review.simulation_result_id,
                    operator_name=review.operator_name,
                    decision=review.decision.value,
                    reason=review.reason,
                    reviewed_at=review.reviewed_at,
                    created_at=now,
                )
            )
            await self.session.flush()
        return review

    async def get_simulation(
        self, simulation_result_id: str
    ) -> StoredVirtualOrderSimulation | None:
        row = await self._get_run_row(simulation_result_id)
        if row is None:
            return None
        reconciliation_rows = (
            await self.session.execute(
                select(ReconciliationRow)
                .where(ReconciliationRow.simulation_result_id == simulation_result_id)
                .order_by(ReconciliationRow.created_at, ReconciliationRow.id)
            )
        ).scalars().all()
        review_rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.simulation_result_id == simulation_result_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return StoredVirtualOrderSimulation(
            simulation=self._run_from_row(row),
            reconciliations=[self._reconciliation_from_row(item) for item in reconciliation_rows],
            reviews=[self._review_from_row(item) for item in review_rows],
        )

    async def _record_reconciliation(
        self, reconciliation: VirtualOrderSimulationReconciliation
    ) -> None:
        existing = await self.session.scalar(
            select(ReconciliationRow).where(
                ReconciliationRow.reconciliation_id
                == reconciliation.reconciliation_id
            )
        )
        if existing is not None:
            if existing.output_fingerprint != reconciliation.output_fingerprint:
                raise VirtualOrderSimulationRepositoryError(
                    "P7C_RECONCILIATION_FINGERPRINT_CONFLICT"
                )
            return
        self.session.add(
            ReconciliationRow(
                reconciliation_id=reconciliation.reconciliation_id,
                simulation_result_id=reconciliation.simulation_result_id,
                status=reconciliation.status.value,
                cash_delta_expected_krw=reconciliation.cash_delta_expected_krw,
                cash_delta_actual_krw=reconciliation.cash_delta_actual_krw,
                position_delta_expected_quantity=(
                    reconciliation.position_delta_expected_quantity
                ),
                position_delta_actual_quantity=(
                    reconciliation.position_delta_actual_quantity
                ),
                ledger_fingerprint=reconciliation.ledger_fingerprint,
                replay_fingerprint=reconciliation.replay_fingerprint,
                reason_codes_json=reconciliation.reason_codes,
                output_fingerprint=reconciliation.output_fingerprint,
                created_at=reconciliation.created_at,
            )
        )
        await self.session.flush()

    async def _get_run_row(self, simulation_result_id: str) -> SimulationRunRow | None:
        return await self.session.scalar(
            select(SimulationRunRow).where(
                SimulationRunRow.simulation_result_id == simulation_result_id
            )
        )

    @staticmethod
    def _persisted_from_result(
        result: KisVirtualOrderSimulationResult, *, created_at: datetime
    ) -> PersistedVirtualOrderSimulation:
        fill = result.fills[0] if result.fills else None
        commission = sum((item.commission_krw for item in result.fills), Decimal("0"))
        tax = sum((item.transaction_tax_krw for item in result.fills), Decimal("0"))
        slippage = sum((item.slippage_cost_krw for item in result.fills), Decimal("0"))
        return PersistedVirtualOrderSimulation(
            simulation_result_id=result.simulation_id,
            status=result.status,
            boundary_decision_id=result.boundary_decision_id,
            simulated_order_id=result.simulated_order_id,
            simulated_fill_id=fill.simulated_fill_id if fill else None,
            paper_session_id=result.paper_session_id,
            symbol=result.symbol,
            side=result.side.value,
            fill_mode=result.fill_mode.value,
            order_status=result.order_status.value,
            fill_status=result.order_status.value if fill else None,
            quantity=result.requested_quantity,
            filled_quantity=result.filled_quantity,
            limit_price_krw=result.limit_price_krw,
            fill_price_krw=fill.execution_price_krw if fill else None,
            cash_impact_krw=result.ledger.cash_impact_krw,
            position_delta_quantity=result.ledger.position_delta_quantity,
            cost_krw=commission,
            tax_krw=tax,
            slippage_krw=slippage,
            ledger_fingerprint=result.ledger.ledger_fingerprint,
            replay_fingerprint=result.replay_fingerprint,
            output_fingerprint=result.output_fingerprint,
            submitted=result.submitted,
            order_endpoint_called=result.order_endpoint_called,
            signing_endpoint_called=result.signing_endpoint_called,
            cash_order_endpoint_called=result.cash_order_endpoint_called,
            oms_submit_attempted=result.oms_submit_attempted,
            live_auto_enabled=result.live_auto_enabled,
            kis_real_order_enabled=result.kis_real_order_enabled,
            created_at=created_at,
        )

    @staticmethod
    def _run_to_row(item: PersistedVirtualOrderSimulation) -> SimulationRunRow:
        return SimulationRunRow(**item.model_dump())

    @staticmethod
    def _run_from_row(row: SimulationRunRow) -> PersistedVirtualOrderSimulation:
        return PersistedVirtualOrderSimulation(
            simulation_result_id=row.simulation_result_id,
            status=row.status,
            boundary_decision_id=row.boundary_decision_id,
            simulated_order_id=row.simulated_order_id,
            simulated_fill_id=row.simulated_fill_id,
            paper_session_id=row.paper_session_id,
            symbol=row.symbol,
            side=row.side,
            fill_mode=row.fill_mode,
            order_status=row.order_status,
            fill_status=row.fill_status,
            quantity=row.quantity,
            filled_quantity=row.filled_quantity,
            limit_price_krw=row.limit_price_krw,
            fill_price_krw=row.fill_price_krw,
            cash_impact_krw=row.cash_impact_krw,
            position_delta_quantity=row.position_delta_quantity,
            cost_krw=row.cost_krw,
            tax_krw=row.tax_krw,
            slippage_krw=row.slippage_krw,
            ledger_fingerprint=row.ledger_fingerprint,
            replay_fingerprint=row.replay_fingerprint,
            output_fingerprint=row.output_fingerprint,
            submitted=row.submitted,
            order_endpoint_called=row.order_endpoint_called,
            signing_endpoint_called=row.signing_endpoint_called,
            cash_order_endpoint_called=row.cash_order_endpoint_called,
            oms_submit_attempted=row.oms_submit_attempted,
            live_auto_enabled=row.live_auto_enabled,
            kis_real_order_enabled=row.kis_real_order_enabled,
            created_at=_as_kst(row.created_at),
        )

    @staticmethod
    def _reconciliation_from_row(
        row: ReconciliationRow,
    ) -> VirtualOrderSimulationReconciliation:
        return VirtualOrderSimulationReconciliation(
            reconciliation_id=row.reconciliation_id,
            simulation_result_id=row.simulation_result_id,
            status=row.status,
            cash_delta_expected_krw=row.cash_delta_expected_krw,
            cash_delta_actual_krw=row.cash_delta_actual_krw,
            position_delta_expected_quantity=row.position_delta_expected_quantity,
            position_delta_actual_quantity=row.position_delta_actual_quantity,
            ledger_fingerprint=row.ledger_fingerprint,
            replay_fingerprint=row.replay_fingerprint,
            reason_codes=list(row.reason_codes_json),
            output_fingerprint=row.output_fingerprint,
            created_at=_as_kst(row.created_at),
        )

    @staticmethod
    def _review_from_row(row: ReviewRow) -> VirtualOrderSimulationReview:
        payload = {
            "simulation_result_id": row.simulation_result_id,
            "operator_name": row.operator_name,
            "decision": row.decision,
            "reason": row.reason,
            "reviewed_at": _as_kst(row.reviewed_at),
        }
        fingerprint = simulation_review_fingerprint(payload)
        return VirtualOrderSimulationReview(
            review_id=row.review_id,
            output_fingerprint=fingerprint,
            **payload,
        )

    @staticmethod
    def _assert_aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualOrderSimulationRepositoryError("P7C_TIME_NOT_AWARE")
