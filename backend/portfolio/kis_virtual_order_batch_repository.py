"""Async append-only P7E repository with reconstruction-based replay audit."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_order_batch import (
    KisVirtualOrderBatchItemRecord as ItemRow,
    KisVirtualOrderBatchRecord as BatchRow,
    KisVirtualOrderBatchReviewRecord as ReviewRow,
)
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
    VirtualOrderBatchItem,
)
from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    assert_batch_persistable,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchReplayStatus,
    BatchReviewDecision,
    StoredVirtualOrderBatch,
    VirtualOrderBatchPersistenceReceipt,
    VirtualOrderBatchReplayAudit,
    VirtualOrderBatchReview,
    virtual_order_batch_replay_audit_fingerprint,
    virtual_order_batch_review_fingerprint,
)
from backend.portfolio.kis_virtual_order_models import (
    virtual_order_intent_fingerprint,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualOrderBatchRepositoryError(RuntimeError):
    """Raised when durable batch evidence is missing, conflicting, or corrupt."""


class VirtualOrderBatchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_batch(
        self,
        batch: VirtualOrderBatch,
        *,
        now: datetime,
    ) -> VirtualOrderBatchPersistenceReceipt:
        self._assert_aware(now)
        assert_batch_persistable(batch)
        existing = await self._get_batch_row(batch.batch_id)
        if existing is not None:
            if existing.output_fingerprint != batch.output_fingerprint:
                raise VirtualOrderBatchRepositoryError(
                    "P7E_BATCH_FINGERPRINT_CONFLICT"
                )
            # Reconstruct the stored evidence before declaring an idempotent hit.
            await self.get_batch(batch.batch_id, now=now)
            return VirtualOrderBatchPersistenceReceipt(
                batch_id=batch.batch_id,
                output_fingerprint=batch.output_fingerprint,
                item_count=len(batch.items),
                stored=False,
                idempotent=True,
            )

        self.session.add(
            BatchRow(
                batch_id=batch.batch_id,
                schema_version=batch.schema_version,
                source=batch.source.value,
                portfolio_snapshot_id=batch.portfolio_snapshot_id,
                portfolio_output_fingerprint=batch.portfolio_output_fingerprint,
                status=batch.status.value,
                readiness=batch.readiness.value,
                source_operator_review_state=batch.operator_review_state.value,
                source_downstream_ready=batch.downstream_ready,
                item_count=len(batch.items),
                batch_notional_krw=batch.impact.batch_notional_krw,
                turnover_rate=str(batch.impact.turnover_rate),
                impact_fingerprint=batch.impact.impact_fingerprint,
                replay_fingerprint=batch.impact.replay_fingerprint,
                output_fingerprint=batch.output_fingerprint,
                policy_evidence_json=batch.policy.model_dump(mode="json"),
                impact_evidence_json=batch.impact.model_dump(mode="json"),
                reason_codes_json=batch.reason_codes,
                submitted=batch.submitted,
                order_endpoint_called=batch.order_endpoint_called,
                signing_endpoint_called=batch.signing_endpoint_called,
                cash_order_endpoint_called=batch.cash_order_endpoint_called,
                oms_submit_attempted=batch.oms_submit_attempted,
                live_auto_enabled=batch.live_auto_enabled,
                kis_real_order_enabled=batch.kis_real_order_enabled,
                evaluated_at=batch.evaluated_at,
                created_at=now,
            )
        )
        await self.session.flush()
        for index, item in enumerate(batch.items):
            self.session.add(
                ItemRow(
                    batch_id=batch.batch_id,
                    item_index=index,
                    client_intent_ref=item.intent.client_intent_ref,
                    intent_fingerprint=virtual_order_intent_fingerprint(item.intent),
                    boundary_decision_id=item.boundary_decision.decision_id,
                    boundary_output_fingerprint=item.boundary_decision.output_fingerprint,
                    symbol=item.intent.symbol,
                    side=item.intent.side.value,
                    quantity=item.intent.quantity,
                    limit_price_krw=item.intent.limit_price_krw,
                    intended_notional_krw=item.intent.intended_notional_krw,
                    sector=item.impact.sector,
                    theme=item.impact.theme,
                    estimated_commission_krw=item.impact.estimated_commission_krw,
                    estimated_tax_krw=item.impact.estimated_tax_krw,
                    estimated_slippage_krw=item.impact.estimated_slippage_krw,
                    estimated_cash_impact_krw=item.impact.estimated_cash_impact_krw,
                    position_delta_quantity=item.impact.position_delta_quantity,
                    intent_evidence_json=item.intent.model_dump(mode="json"),
                    boundary_evidence_json=item.boundary_decision.model_dump(mode="json"),
                    impact_evidence_json=item.impact.model_dump(mode="json"),
                    created_at=now,
                )
            )
        await self.session.flush()
        return VirtualOrderBatchPersistenceReceipt(
            batch_id=batch.batch_id,
            output_fingerprint=batch.output_fingerprint,
            item_count=len(batch.items),
            stored=True,
            idempotent=False,
        )

    async def record_review(
        self,
        batch_id: str,
        *,
        operator_name: str,
        decision: BatchReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> VirtualOrderBatchReview:
        self._assert_aware(now)
        # A review can only attach to evidence that passes replay reconstruction.
        if await self.get_batch(batch_id, now=now) is None:
            raise VirtualOrderBatchRepositoryError("P7E_BATCH_NOT_FOUND")
        payload = {
            "batch_id": batch_id,
            "operator_name": operator_name.strip(),
            "decision": BatchReviewDecision(decision).value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        fingerprint = virtual_order_batch_review_fingerprint(payload)
        review = VirtualOrderBatchReview(
            review_id="VBREV-" + fingerprint[:24],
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
                    batch_id=review.batch_id,
                    operator_name=review.operator_name,
                    decision=review.decision.value,
                    reason=review.reason,
                    reviewed_at=review.reviewed_at,
                    created_at=now,
                )
            )
            await self.session.flush()
        return review

    async def get_batch(
        self,
        batch_id: str,
        *,
        now: datetime,
    ) -> StoredVirtualOrderBatch | None:
        self._assert_aware(now)
        row = await self._get_batch_row(batch_id)
        if row is None:
            return None
        item_rows = (
            await self.session.execute(
                select(ItemRow)
                .where(ItemRow.batch_id == batch_id)
                .order_by(ItemRow.item_index)
            )
        ).scalars().all()
        review_rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.batch_id == batch_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        batch = self._reconstruct_batch(row, list(item_rows))
        audit = self._build_replay_audit(row, batch, len(item_rows), now=now)
        return StoredVirtualOrderBatch(
            batch=batch,
            reviews=[self._review_from_row(item) for item in review_rows],
            replay_audit=audit,
            persisted_at=_as_kst(row.created_at),
        )

    async def _get_batch_row(self, batch_id: str) -> BatchRow | None:
        return await self.session.scalar(
            select(BatchRow).where(BatchRow.batch_id == batch_id)
        )

    def _reconstruct_batch(
        self, row: BatchRow, item_rows: list[ItemRow]
    ) -> VirtualOrderBatch:
        try:
            items: list[VirtualOrderBatchItem] = []
            for item_row in item_rows:
                item = VirtualOrderBatchItem.model_validate(
                    {
                        "intent": item_row.intent_evidence_json,
                        "boundary_decision": item_row.boundary_evidence_json,
                        "impact": item_row.impact_evidence_json,
                    }
                )
                self._assert_item_columns(item_row, item)
                items.append(item)
            batch = VirtualOrderBatch.model_validate(
                {
                    "batch_id": row.batch_id,
                    "schema_version": row.schema_version,
                    "source": row.source,
                    "portfolio_snapshot_id": row.portfolio_snapshot_id,
                    "portfolio_output_fingerprint": row.portfolio_output_fingerprint,
                    "items": items,
                    "policy": row.policy_evidence_json,
                    "impact": row.impact_evidence_json,
                    "status": row.status,
                    "readiness": row.readiness,
                    "reason_codes": row.reason_codes_json,
                    "operator_review_state": row.source_operator_review_state,
                    "downstream_ready": row.source_downstream_ready,
                    "submitted": row.submitted,
                    "order_endpoint_called": row.order_endpoint_called,
                    "signing_endpoint_called": row.signing_endpoint_called,
                    "cash_order_endpoint_called": row.cash_order_endpoint_called,
                    "oms_submit_attempted": row.oms_submit_attempted,
                    "live_auto_enabled": row.live_auto_enabled,
                    "kis_real_order_enabled": row.kis_real_order_enabled,
                    "evaluated_at": _as_kst(row.evaluated_at),
                    "output_fingerprint": row.output_fingerprint,
                }
            )
            if len(items) != row.item_count:
                raise ValueError("item count mismatch")
            if batch.impact.batch_notional_krw != row.batch_notional_krw:
                raise ValueError("batch notional mismatch")
            if batch.impact.turnover_rate != Decimal(row.turnover_rate):
                raise ValueError("turnover mismatch")
            if batch.impact.impact_fingerprint != row.impact_fingerprint:
                raise ValueError("impact fingerprint mismatch")
            if batch.impact.replay_fingerprint != row.replay_fingerprint:
                raise ValueError("replay fingerprint mismatch")
            assert_batch_persistable(batch)
            return batch
        except Exception as exc:
            raise VirtualOrderBatchRepositoryError(
                "P7E_REPLAY_FINGERPRINT_MISMATCH"
            ) from exc

    @staticmethod
    def _assert_item_columns(row: ItemRow, item: VirtualOrderBatchItem) -> None:
        expected = (
            row.client_intent_ref == item.intent.client_intent_ref
            and row.intent_fingerprint == virtual_order_intent_fingerprint(item.intent)
            and row.boundary_decision_id == item.boundary_decision.decision_id
            and row.boundary_output_fingerprint
            == item.boundary_decision.output_fingerprint
            and row.symbol == item.intent.symbol
            and row.side == item.intent.side.value
            and row.quantity == item.intent.quantity
            and row.limit_price_krw == item.intent.limit_price_krw
            and row.intended_notional_krw == item.intent.intended_notional_krw
            and row.sector == item.impact.sector
            and row.theme == item.impact.theme
            and row.estimated_commission_krw == item.impact.estimated_commission_krw
            and row.estimated_tax_krw == item.impact.estimated_tax_krw
            and row.estimated_slippage_krw == item.impact.estimated_slippage_krw
            and row.estimated_cash_impact_krw == item.impact.estimated_cash_impact_krw
            and row.position_delta_quantity == item.impact.position_delta_quantity
        )
        if not expected:
            raise ValueError("batch item column/evidence mismatch")

    @staticmethod
    def _build_replay_audit(
        row: BatchRow,
        batch: VirtualOrderBatch,
        actual_item_count: int,
        *,
        now: datetime,
    ) -> VirtualOrderBatchReplayAudit:
        payload = {
            "batch_id": row.batch_id,
            "status": BatchReplayStatus.PASS.value,
            "expected_output_fingerprint": row.output_fingerprint,
            "actual_output_fingerprint": batch.output_fingerprint,
            "impact_fingerprint": batch.impact.impact_fingerprint,
            "replay_fingerprint": batch.impact.replay_fingerprint,
            "item_count_expected": row.item_count,
            "item_count_actual": actual_item_count,
            "reason_codes": ["P7E_REPLAY_AUDIT_PASS"],
        }
        fingerprint = virtual_order_batch_replay_audit_fingerprint(payload)
        return VirtualOrderBatchReplayAudit(
            audit_id="VBRA-" + fingerprint[:24],
            output_fingerprint=fingerprint,
            checked_at=now,
            **payload,
        )

    @staticmethod
    def _review_from_row(row: ReviewRow) -> VirtualOrderBatchReview:
        payload = {
            "batch_id": row.batch_id,
            "operator_name": row.operator_name,
            "decision": row.decision,
            "reason": row.reason,
            "reviewed_at": _as_kst(row.reviewed_at),
        }
        fingerprint = virtual_order_batch_review_fingerprint(payload)
        return VirtualOrderBatchReview(
            review_id=row.review_id,
            output_fingerprint=fingerprint,
            **payload,
        )

    @staticmethod
    def _assert_aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualOrderBatchRepositoryError("P7E_TIME_NOT_AWARE")
