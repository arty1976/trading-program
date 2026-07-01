"""Append-only P7H review and promotion evidence repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_paper_promotion import (
    KisVirtualPaperRunPromotionEvidenceRecord as PromotionRow,
    KisVirtualPaperRunReviewRecord as ReviewRow,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    KisVirtualBatchPaperRun,
)
from backend.portfolio.kis_virtual_batch_execution_repository import (
    VirtualBatchExecutionRepository,
)
from backend.portfolio.kis_virtual_paper_promotion_contracts import (
    assert_paper_run_promotion_evidence_safe,
    assert_paper_run_promotion_source_safe,
)
from backend.portfolio.kis_virtual_paper_promotion_gate import (
    evaluate_paper_run_promotion,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionPersistenceReceipt,
    PaperRunPromotionReview,
    PaperRunPromotionStatus,
    PaperRunReviewDecision,
    StoredPaperRunPromotion,
    paper_run_promotion_review_fingerprint,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualPaperPromotionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, sealed, or corrupt P7H evidence."""


class VirtualPaperPromotionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.execution_repository = VirtualBatchExecutionRepository(session)

    async def get_source(
        self, paper_run_id: str
    ) -> tuple[KisVirtualBatchExecutionPlan, KisVirtualBatchPaperRun]:
        run = await self.execution_repository.get_run(paper_run_id)
        if run is None:
            raise VirtualPaperPromotionRepositoryError("P7H_PAPER_RUN_NOT_FOUND")
        if run.paper_run_id != paper_run_id:
            raise VirtualPaperPromotionRepositoryError("P7H_PAPER_RUN_LINEAGE_MISMATCH")
        plan = await self.execution_repository.get_plan(run.execution_plan_id)
        if plan is None:
            raise VirtualPaperPromotionRepositoryError("P7H_EXECUTION_PLAN_NOT_FOUND")
        try:
            assert_paper_run_promotion_source_safe(plan, run)
        except Exception as exc:
            raise VirtualPaperPromotionRepositoryError("P7H_SOURCE_REPLAY_MISMATCH") from exc
        return plan, run

    async def record_review(
        self,
        paper_run_id: str,
        *,
        operator_name: str,
        decision: PaperRunReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> PaperRunPromotionReview:
        self._aware(now)
        if await self._promotion_row(paper_run_id) is not None:
            raise VirtualPaperPromotionRepositoryError("P7H_PROMOTION_ALREADY_SEALED")
        plan, run = await self.get_source(paper_run_id)
        payload = {
            "paper_run_id": run.paper_run_id,
            "execution_plan_id": plan.execution_plan_id,
            "operator_name": operator_name.strip(),
            "decision": PaperRunReviewDecision(decision).value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        fingerprint = paper_run_promotion_review_fingerprint(payload)
        review = PaperRunPromotionReview(
            review_id="VPRV-" + fingerprint[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            stored = self._review_from_row(existing)
            if stored != review:
                raise VirtualPaperPromotionRepositoryError("P7H_REVIEW_ID_CONFLICT")
            return stored
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                paper_run_id=review.paper_run_id,
                execution_plan_id=review.execution_plan_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def list_reviews(self, paper_run_id: str) -> list[PaperRunPromotionReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.paper_run_id == paper_run_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def evaluate(
        self, paper_run_id: str, *, now: datetime
    ) -> PaperRunPromotionEvidence:
        self._aware(now)
        plan, run = await self.get_source(paper_run_id)
        reviews = await self.list_reviews(paper_run_id)
        return evaluate_paper_run_promotion(plan, run, reviews, now=now)

    async def record_promotion(
        self,
        evidence: PaperRunPromotionEvidence,
        *,
        now: datetime,
    ) -> PaperRunPromotionPersistenceReceipt:
        self._aware(now)
        assert_paper_run_promotion_evidence_safe(evidence)
        if evidence.status is PaperRunPromotionStatus.NOT_READY:
            raise VirtualPaperPromotionRepositoryError("P7H_NOT_READY_NOT_PERSISTABLE")
        plan, run = await self.get_source(evidence.paper_run_id)
        reviews = await self.list_reviews(evidence.paper_run_id)
        expected = evaluate_paper_run_promotion(plan, run, reviews, now=evidence.created_at)
        if expected.output_fingerprint != evidence.output_fingerprint:
            raise VirtualPaperPromotionRepositoryError("P7H_PROMOTION_RECALCULATION_MISMATCH")

        existing = await self._promotion_row(evidence.paper_run_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise VirtualPaperPromotionRepositoryError("P7H_PROMOTION_FINGERPRINT_CONFLICT")
            await self.get_promotion(evidence.paper_run_id)
            return PaperRunPromotionPersistenceReceipt(
                promotion_id=evidence.promotion_id,
                paper_run_id=evidence.paper_run_id,
                output_fingerprint=evidence.output_fingerprint,
                status=evidence.status,
                stored=False,
                idempotent=True,
            )

        self.session.add(
            PromotionRow(
                promotion_id=evidence.promotion_id,
                paper_run_id=evidence.paper_run_id,
                execution_plan_id=evidence.execution_plan_id,
                paper_session_id=evidence.paper_session_id,
                status=evidence.status.value,
                paper_run_status=evidence.paper_run_status.value,
                item_count=evidence.item_count,
                executed_count=evidence.executed_count,
                failed_count=evidence.failed_count,
                skipped_count=evidence.skipped_count,
                total_cash_impact_krw=evidence.total_cash_impact_krw,
                total_position_delta_json=evidence.total_position_delta,
                ledger_fingerprint=evidence.ledger_fingerprint,
                replay_fingerprint=evidence.replay_fingerprint,
                output_fingerprint=evidence.output_fingerprint,
                reason_codes_json=evidence.reason_codes,
                submitted=evidence.submitted,
                order_endpoint_called=evidence.order_endpoint_called,
                signing_endpoint_called=evidence.signing_endpoint_called,
                cash_order_endpoint_called=evidence.cash_order_endpoint_called,
                oms_submit_attempted=evidence.oms_submit_attempted,
                live_auto_enabled=evidence.live_auto_enabled,
                kis_real_order_enabled=evidence.kis_real_order_enabled,
                created_at=now,
            )
        )
        await self.session.flush()
        return PaperRunPromotionPersistenceReceipt(
            promotion_id=evidence.promotion_id,
            paper_run_id=evidence.paper_run_id,
            output_fingerprint=evidence.output_fingerprint,
            status=evidence.status,
            stored=True,
            idempotent=False,
        )

    async def get_promotion(
        self, paper_run_id: str
    ) -> StoredPaperRunPromotion | None:
        row = await self._promotion_row(paper_run_id)
        if row is None:
            return None
        plan, run = await self.get_source(paper_run_id)
        reviews = await self.list_reviews(paper_run_id)
        try:
            evidence = PaperRunPromotionEvidence(
                promotion_id=row.promotion_id,
                paper_run_id=row.paper_run_id,
                execution_plan_id=row.execution_plan_id,
                paper_session_id=row.paper_session_id,
                status=row.status,
                paper_run_status=row.paper_run_status,
                item_count=row.item_count,
                executed_count=row.executed_count,
                failed_count=row.failed_count,
                skipped_count=row.skipped_count,
                total_cash_impact_krw=row.total_cash_impact_krw,
                total_position_delta=dict(row.total_position_delta_json),
                ledger_fingerprint=row.ledger_fingerprint,
                replay_fingerprint=row.replay_fingerprint,
                output_fingerprint=row.output_fingerprint,
                reason_codes=list(row.reason_codes_json),
                submitted=row.submitted,
                order_endpoint_called=row.order_endpoint_called,
                signing_endpoint_called=row.signing_endpoint_called,
                cash_order_endpoint_called=row.cash_order_endpoint_called,
                oms_submit_attempted=row.oms_submit_attempted,
                live_auto_enabled=row.live_auto_enabled,
                kis_real_order_enabled=row.kis_real_order_enabled,
                created_at=_as_kst(row.created_at),
            )
            expected = evaluate_paper_run_promotion(
                plan, run, reviews, now=evidence.created_at
            )
            if expected.output_fingerprint != evidence.output_fingerprint:
                raise ValueError("promotion replay mismatch")
            assert_paper_run_promotion_evidence_safe(evidence)
        except Exception as exc:
            raise VirtualPaperPromotionRepositoryError("P7H_PROMOTION_REPLAY_MISMATCH") from exc
        return StoredPaperRunPromotion(
            evidence=evidence,
            reviews=reviews,
            persisted_at=_as_kst(row.created_at),
        )

    async def _promotion_row(self, paper_run_id: str) -> PromotionRow | None:
        return await self.session.scalar(
            select(PromotionRow).where(PromotionRow.paper_run_id == paper_run_id)
        )

    @staticmethod
    def _review_from_row(row: ReviewRow) -> PaperRunPromotionReview:
        return PaperRunPromotionReview(
            review_id=row.review_id,
            paper_run_id=row.paper_run_id,
            execution_plan_id=row.execution_plan_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualPaperPromotionRepositoryError("P7H_TIME_NOT_AWARE")
