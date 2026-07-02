"""Append-only P7J multi-run readiness repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_multirun_readiness import (
    KisVirtualMultirunReadinessRecord as ReadinessRow,
    KisVirtualMultirunReadinessReviewRecord as ReviewRow,
    KisVirtualMultirunReadinessRevocationRecord as RevocationRow,
    KisVirtualMultirunReadinessRunRecord as RunRow,
    KisVirtualMultirunReadinessSupersessionRecord as SupersessionRow,
)
from backend.portfolio.kis_virtual_multirun_persistence_contracts import (
    assert_multirun_persistable,
    evaluate_multirun_persistence_status,
)
from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunReadinessPersistenceReceipt,
    MultirunPersistenceStatus,
    MultirunReadinessReview,
    MultirunReadinessRevocation,
    MultirunReadinessSupersession,
    MultirunReviewDecision,
    StoredMultirunReadiness,
    multirun_metrics_fingerprint,
    multirun_policy_fingerprint,
    multirun_review_fingerprint,
    multirun_revocation_fingerprint,
    multirun_supersession_fingerprint,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
    MultirunReadinessStatus,
    PaperRunReadinessInput,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualMultirunRepositoryError(RuntimeError):
    """Raised for missing, conflicting, terminal, or corrupt P7J records."""


class VirtualMultirunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_readiness(
        self,
        evidence: KisVirtualMultirunReadinessEvidence,
        companions: list[PaperRunReadinessInput],
        *,
        now: datetime,
    ) -> MultirunReadinessPersistenceReceipt:
        self._aware(now)
        assert_multirun_persistable(evidence, companions)
        existing = await self._readiness_row(evidence.readiness_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise VirtualMultirunRepositoryError("P7J_READINESS_FINGERPRINT_CONFLICT")
            await self.get_readiness(evidence.readiness_id)
            return MultirunReadinessPersistenceReceipt(
                readiness_id=evidence.readiness_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )
        metrics = evidence.metrics
        self.session.add(ReadinessRow(
            readiness_id=evidence.readiness_id, schema_version=evidence.schema_version,
            status=evidence.status.value, run_count=metrics.run_count,
            session_count=metrics.session_count, strategy_count=metrics.strategy_count,
            batch_count=metrics.batch_count, period_days=metrics.period_days,
            total_executed_items=metrics.total_executed_items,
            total_failed_items=metrics.total_failed_items,
            total_skipped_items=metrics.total_skipped_items,
            total_cash_impact_krw=metrics.total_cash_impact_krw,
            gross_notional_krw=metrics.gross_notional_krw,
            estimated_cost_krw=metrics.estimated_cost_krw,
            estimated_tax_krw=metrics.estimated_tax_krw,
            estimated_slippage_krw=metrics.estimated_slippage_krw,
            symbol_count=metrics.symbol_count,
            positive_cash_impact_count=metrics.positive_cash_impact_count,
            negative_cash_impact_count=metrics.negative_cash_impact_count,
            max_single_run_loss_krw=metrics.max_single_run_loss_krw,
            cumulative_pnl_proxy_krw=metrics.cumulative_pnl_proxy_krw,
            replay_parity_rate=metrics.replay_parity_rate,
            failure_rate=metrics.failure_rate, rollback_rate=metrics.rollback_rate,
            min_ready_runs=evidence.policy.min_ready_runs,
            policy_json=evidence.policy.model_dump(mode="json"),
            metrics_json=evidence.metrics.model_dump(mode="json"),
            promotion_ids_json=evidence.promotion_ids,
            paper_run_ids_json=evidence.paper_run_ids,
            paper_session_ids_json=evidence.paper_session_ids,
            input_fingerprints_json=evidence.input_fingerprints,
            reason_codes_json=evidence.reason_codes,
            policy_fingerprint=multirun_policy_fingerprint(evidence),
            metrics_fingerprint=multirun_metrics_fingerprint(evidence),
            output_fingerprint=evidence.output_fingerprint,
            virtual_execution_allowed=evidence.virtual_execution_allowed,
            submitted=evidence.submitted,
            order_endpoint_called=evidence.order_endpoint_called,
            signing_endpoint_called=evidence.signing_endpoint_called,
            cash_order_endpoint_called=evidence.cash_order_endpoint_called,
            oms_submit_attempted=evidence.oms_submit_attempted,
            live_auto_enabled=evidence.live_auto_enabled,
            kis_real_order_enabled=evidence.kis_real_order_enabled,
            generated_at=evidence.generated_at, created_at=now,
        ))
        for index, companion in enumerate(sorted(companions, key=lambda item: item.promotion.promotion_id)):
            self.session.add(RunRow(
                readiness_id=evidence.readiness_id,
                paper_run_id=companion.promotion.paper_run_id,
                promotion_id=companion.promotion.promotion_id,
                paper_session_id=companion.promotion.paper_session_id,
                batch_id=companion.batch_id, strategy_id=companion.strategy_id,
                run_fingerprint=companion.promotion.output_fingerprint,
                metric_companion_fingerprint=companion.input_fingerprint,
                metric_companion_json=companion.model_dump(mode="json"),
                item_index=index, created_at=now,
            ))
        await self.session.flush()
        return MultirunReadinessPersistenceReceipt(
            readiness_id=evidence.readiness_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_readiness(self, readiness_id: str) -> StoredMultirunReadiness | None:
        row = await self._readiness_row(readiness_id)
        if row is None:
            return None
        run_rows = (await self.session.execute(select(RunRow).where(RunRow.readiness_id == readiness_id).order_by(RunRow.item_index))).scalars().all()
        reviews = await self.list_reviews(readiness_id)
        revocations = await self.list_revocations(readiness_id)
        superseded_by = await self._outgoing_supersession(readiness_id)
        supersedes = await self._incoming_supersessions(readiness_id)
        try:
            evidence = KisVirtualMultirunReadinessEvidence(
                readiness_id=row.readiness_id, schema_version=row.schema_version,
                status=row.status, policy=dict(row.policy_json), metrics=dict(row.metrics_json),
                promotion_ids=list(row.promotion_ids_json), paper_run_ids=list(row.paper_run_ids_json),
                paper_session_ids=list(row.paper_session_ids_json), input_fingerprints=list(row.input_fingerprints_json),
                reason_codes=list(row.reason_codes_json), submitted=row.submitted,
                virtual_execution_allowed=row.virtual_execution_allowed,
                order_endpoint_called=row.order_endpoint_called, signing_endpoint_called=row.signing_endpoint_called,
                cash_order_endpoint_called=row.cash_order_endpoint_called, oms_submit_attempted=row.oms_submit_attempted,
                live_auto_enabled=row.live_auto_enabled, kis_real_order_enabled=row.kis_real_order_enabled,
                generated_at=_as_kst(row.generated_at), output_fingerprint=row.output_fingerprint,
            )
            companions = [PaperRunReadinessInput.model_validate(dict(item.metric_companion_json)) for item in run_rows]
            assert_multirun_persistable(evidence, companions)
            if row.policy_fingerprint != multirun_policy_fingerprint(evidence):
                raise ValueError("policy fingerprint mismatch")
            if row.metrics_fingerprint != multirun_metrics_fingerprint(evidence):
                raise ValueError("metrics fingerprint mismatch")
            for companion, run_row in zip(sorted(companions, key=lambda item: item.promotion.promotion_id), run_rows, strict=True):
                if companion.input_fingerprint != run_row.metric_companion_fingerprint or companion.promotion.output_fingerprint != run_row.run_fingerprint:
                    raise ValueError("run companion fingerprint mismatch")
        except Exception as exc:
            raise VirtualMultirunRepositoryError("P7J_READINESS_REPLAY_MISMATCH") from exc
        status = evaluate_multirun_persistence_status(evidence, reviews, revoked=bool(revocations), superseded=superseded_by is not None)
        return StoredMultirunReadiness(
            evidence=evidence, run_companions=companions, reviews=reviews,
            revocations=revocations, superseded_by=superseded_by,
            supersedes=supersedes, readiness_status=status,
            policy_fingerprint=row.policy_fingerprint,
            metrics_fingerprint=row.metrics_fingerprint,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(self, readiness_id: str, *, operator_name: str, decision: MultirunReviewDecision | str, reason: str, now: datetime) -> MultirunReadinessReview:
        self._aware(now)
        stored = await self._require_active(readiness_id)
        normalized = MultirunReviewDecision(decision)
        if normalized is MultirunReviewDecision.APPROVED and stored.evidence.status is not MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY:
            raise VirtualMultirunRepositoryError("P7J_SOURCE_NOT_APPROVAL_CANDIDATE")
        payload = {"readiness_id": readiness_id, "operator_name": operator_name.strip(), "decision": normalized.value, "reason": reason.strip(), "reviewed_at": now}
        review = MultirunReadinessReview(review_id="MVRV-" + multirun_review_fingerprint(payload)[:24], **payload)
        existing = await self.session.scalar(select(ReviewRow).where(ReviewRow.review_id == review.review_id))
        if existing is not None:
            return self._review_from_row(existing)
        self.session.add(ReviewRow(review_id=review.review_id, readiness_id=readiness_id, operator_name=review.operator_name, decision=review.decision.value, reason=review.reason, reviewed_at=review.reviewed_at, created_at=now))
        await self.session.flush()
        return review

    async def record_revocation(self, readiness_id: str, *, operator_name: str, reason: str, now: datetime) -> MultirunReadinessRevocation:
        self._aware(now)
        stored = await self._require_active(readiness_id)
        if (
            stored.readiness_status
            is not MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW
        ):
            raise VirtualMultirunRepositoryError("P7J_NOT_APPROVED_FOR_REVOCATION")
        payload = {"readiness_id": readiness_id, "operator_name": operator_name.strip(), "reason": reason.strip(), "revoked_at": now}
        event = MultirunReadinessRevocation(revocation_id="MVRK-" + multirun_revocation_fingerprint(payload)[:24], **payload)
        existing = await self.session.scalar(select(RevocationRow).where(RevocationRow.revocation_id == event.revocation_id))
        if existing is not None:
            return self._revocation_from_row(existing)
        self.session.add(RevocationRow(revocation_id=event.revocation_id, readiness_id=readiness_id, operator_name=event.operator_name, reason=event.reason, revoked_at=event.revoked_at, created_at=now))
        await self.session.flush()
        return event

    async def record_supersession(self, old_readiness_id: str, new_readiness_id: str, *, operator_name: str, reason: str, now: datetime) -> MultirunReadinessSupersession:
        self._aware(now)
        await self._require_active(old_readiness_id)
        try:
            await self._require_active(new_readiness_id)
        except VirtualMultirunRepositoryError as exc:
            raise VirtualMultirunRepositoryError("P7J_NEW_READINESS_NOT_ACTIVE") from exc
        payload = {"old_readiness_id": old_readiness_id, "new_readiness_id": new_readiness_id, "operator_name": operator_name.strip(), "reason": reason.strip(), "superseded_at": now}
        event = MultirunReadinessSupersession(supersession_id="MVRS-" + multirun_supersession_fingerprint(payload)[:24], **payload)
        existing = await self.session.scalar(select(SupersessionRow).where(SupersessionRow.supersession_id == event.supersession_id))
        if existing is not None:
            return self._supersession_from_row(existing)
        self.session.add(SupersessionRow(supersession_id=event.supersession_id, old_readiness_id=old_readiness_id, new_readiness_id=new_readiness_id, operator_name=event.operator_name, reason=event.reason, superseded_at=event.superseded_at, created_at=now))
        await self.session.flush()
        return event

    async def list_reviews(self, readiness_id: str) -> list[MultirunReadinessReview]:
        rows = (await self.session.execute(select(ReviewRow).where(ReviewRow.readiness_id == readiness_id).order_by(ReviewRow.reviewed_at, ReviewRow.id))).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_revocations(self, readiness_id: str) -> list[MultirunReadinessRevocation]:
        rows = (await self.session.execute(select(RevocationRow).where(RevocationRow.readiness_id == readiness_id).order_by(RevocationRow.revoked_at, RevocationRow.id))).scalars().all()
        return [self._revocation_from_row(row) for row in rows]

    async def _require_active(self, readiness_id: str) -> StoredMultirunReadiness:
        stored = await self.get_readiness(readiness_id)
        if stored is None:
            raise VirtualMultirunRepositoryError("P7J_READINESS_NOT_FOUND")
        if stored.revocations:
            raise VirtualMultirunRepositoryError("P7J_READINESS_REVOKED")
        if stored.superseded_by is not None:
            raise VirtualMultirunRepositoryError("P7J_READINESS_SUPERSEDED")
        return stored

    async def _readiness_row(self, readiness_id: str) -> ReadinessRow | None:
        return await self.session.scalar(select(ReadinessRow).where(ReadinessRow.readiness_id == readiness_id))

    async def _outgoing_supersession(self, readiness_id: str) -> MultirunReadinessSupersession | None:
        row = await self.session.scalar(select(SupersessionRow).where(SupersessionRow.old_readiness_id == readiness_id))
        return self._supersession_from_row(row) if row else None

    async def _incoming_supersessions(self, readiness_id: str) -> list[MultirunReadinessSupersession]:
        rows = (await self.session.execute(select(SupersessionRow).where(SupersessionRow.new_readiness_id == readiness_id).order_by(SupersessionRow.superseded_at, SupersessionRow.id))).scalars().all()
        return [self._supersession_from_row(row) for row in rows]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> MultirunReadinessReview:
        return MultirunReadinessReview(review_id=row.review_id, readiness_id=row.readiness_id, operator_name=row.operator_name, decision=row.decision, reason=row.reason, reviewed_at=_as_kst(row.reviewed_at))

    @staticmethod
    def _revocation_from_row(row: RevocationRow) -> MultirunReadinessRevocation:
        return MultirunReadinessRevocation(revocation_id=row.revocation_id, readiness_id=row.readiness_id, operator_name=row.operator_name, reason=row.reason, revoked_at=_as_kst(row.revoked_at))

    @staticmethod
    def _supersession_from_row(row: SupersessionRow) -> MultirunReadinessSupersession:
        return MultirunReadinessSupersession(supersession_id=row.supersession_id, old_readiness_id=row.old_readiness_id, new_readiness_id=row.new_readiness_id, operator_name=row.operator_name, reason=row.reason, superseded_at=_as_kst(row.superseded_at))

    @staticmethod
    def _aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualMultirunRepositoryError("P7J_TIME_NOT_AWARE")
