"""Append-only P8F pre-trade risk evaluation repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_virtual_pretrade_risk import (
    KisVirtualPretradeRiskEvaluationRecord as EvaluationRow,
    KisVirtualPretradeRiskCandidateRecord as CandidateRow,
    KisVirtualPretradeRiskCheckResultRecord as CheckRow,
    KisVirtualPretradeRiskReviewRecord as ReviewRow,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    KisVirtualPretradeRiskEvidence,
    PretradeRiskStatus,
)
from backend.portfolio.kis_virtual_pretrade_risk_persistence_contracts import (
    assert_pretrade_risk_persistable,
    evaluate_pretrade_risk_persistence_status,
)
from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    PretradeRiskPersistenceReceipt,
    PretradeRiskReview,
    PretradeRiskReviewDecision,
    StoredPretradeRiskEvaluation,
    pretrade_risk_candidate_columns,
    pretrade_risk_check_columns,
    pretrade_risk_from_storage_payload,
    pretrade_risk_review_fingerprint,
    pretrade_risk_storage_payload,
)


KST = ZoneInfo("Asia/Seoul")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class VirtualPretradeRiskRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8F rows."""


class VirtualPretradeRiskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_evaluation(
        self,
        evidence: KisVirtualPretradeRiskEvidence,
        *,
        now: datetime,
    ) -> PretradeRiskPersistenceReceipt:
        self._aware(now)
        assert_pretrade_risk_persistable(evidence)
        existing = await self._evaluation_row(evidence.pretrade_risk_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise VirtualPretradeRiskRepositoryError(
                    "P8F_EVALUATION_FINGERPRINT_CONFLICT"
                )
            await self.get_evaluation(evidence.pretrade_risk_id)
            return PretradeRiskPersistenceReceipt(
                evaluation_id=evidence.pretrade_risk_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )

        self.session.add(
            EvaluationRow(
                evaluation_id=evidence.pretrade_risk_id,
                schema_version=evidence.schema_version,
                status=evidence.status.value,
                policy_id=evidence.policy_id,
                policy_version=evidence.policy_version,
                policy_output_fingerprint=evidence.policy_output_fingerprint,
                source_fingerprint=evidence.source_fingerprint,
                batch_notional_krw=format(evidence.batch_notional_krw.normalize(), "f"),
                candidate_count=len(evidence.candidates),
                context_fingerprint=evidence.context_fingerprint,
                output_fingerprint=evidence.output_fingerprint,
                evidence_json=pretrade_risk_storage_payload(evidence),
                network_calls=evidence.network_calls,
                virtual_execution_allowed=evidence.virtual_execution_allowed,
                order_submission_allowed=evidence.order_submission_allowed,
                hashkey_allowed=evidence.hashkey_allowed,
                signing_allowed=evidence.signing_allowed,
                cash_order_allowed=evidence.cash_order_allowed,
                oms_submit_allowed=evidence.oms_submit_allowed,
                submitted=evidence.submitted,
                order_endpoint_called=evidence.order_endpoint_called,
                signing_endpoint_called=evidence.signing_endpoint_called,
                cash_order_endpoint_called=evidence.cash_order_endpoint_called,
                oms_submit_attempted=evidence.oms_submit_attempted,
                live_auto_enabled=evidence.live_auto_enabled,
                kis_real_order_enabled=evidence.kis_real_order_enabled,
                generated_at=evidence.generated_at,
                created_at=now,
            )
        )
        await self.session.flush()
        for draft in evidence.candidates:
            self.session.add(
                CandidateRow(evaluation_id=evidence.pretrade_risk_id, created_at=now,
                             **pretrade_risk_candidate_columns(draft))
            )
        for result in evidence.check_results:
            self.session.add(
                CheckRow(evaluation_id=evidence.pretrade_risk_id, created_at=now,
                         **pretrade_risk_check_columns(result))
            )
        await self.session.flush()
        return PretradeRiskPersistenceReceipt(
            evaluation_id=evidence.pretrade_risk_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_evaluation(
        self, evaluation_id: str
    ) -> StoredPretradeRiskEvaluation | None:
        row = await self._evaluation_row(evaluation_id)
        if row is None:
            return None
        reviews = await self.list_reviews(evaluation_id)
        try:
            evidence = pretrade_risk_from_storage_payload(dict(row.evidence_json))
            assert_pretrade_risk_persistable(evidence)
            candidate_rows = await self._candidate_rows(evaluation_id)
            check_rows = await self._check_rows(evaluation_id)
            expected_candidates = sorted(
                (pretrade_risk_candidate_columns(item) for item in evidence.candidates),
                key=lambda item: item["internal_order_id"],
            )
            if candidate_rows != expected_candidates:
                raise ValueError("persisted candidate rows mismatch")
            expected_checks = sorted(
                (pretrade_risk_check_columns(item) for item in evidence.check_results),
                key=lambda item: item["check_name"],
            )
            if check_rows != expected_checks:
                raise ValueError("persisted check rows mismatch")
            direct_values = {
                "pretrade_risk_id": row.evaluation_id,
                "schema_version": row.schema_version,
                "status": row.status,
                "policy_id": row.policy_id,
                "policy_version": row.policy_version,
                "policy_output_fingerprint": row.policy_output_fingerprint,
                "source_fingerprint": row.source_fingerprint,
                "context_fingerprint": row.context_fingerprint,
                "output_fingerprint": row.output_fingerprint,
                "network_calls": row.network_calls,
                "virtual_execution_allowed": row.virtual_execution_allowed,
                "order_submission_allowed": row.order_submission_allowed,
                "hashkey_allowed": row.hashkey_allowed,
                "signing_allowed": row.signing_allowed,
                "cash_order_allowed": row.cash_order_allowed,
                "oms_submit_allowed": row.oms_submit_allowed,
                "submitted": row.submitted,
                "order_endpoint_called": row.order_endpoint_called,
                "signing_endpoint_called": row.signing_endpoint_called,
                "cash_order_endpoint_called": row.cash_order_endpoint_called,
                "oms_submit_attempted": row.oms_submit_attempted,
                "live_auto_enabled": row.live_auto_enabled,
                "kis_real_order_enabled": row.kis_real_order_enabled,
            }
            evidence_values = evidence.model_dump(mode="python")
            if any(
                evidence_values[key] != value
                for key, value in direct_values.items()
            ):
                raise ValueError("persisted evaluation column mismatch")
            if row.candidate_count != len(evidence.candidates):
                raise ValueError("persisted candidate count mismatch")
            if row.batch_notional_krw != format(
                evidence.batch_notional_krw.normalize(), "f"
            ):
                raise ValueError("persisted batch notional mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted evaluation timestamp mismatch")
        except Exception as exc:
            raise VirtualPretradeRiskRepositoryError(
                "P8F_EVALUATION_REPLAY_MISMATCH"
            ) from exc
        evaluation_status = evaluate_pretrade_risk_persistence_status(evidence, reviews)
        return StoredPretradeRiskEvaluation(
            evidence=evidence,
            reviews=reviews,
            evaluation_status=evaluation_status,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        evaluation_id: str,
        *,
        operator_name: str,
        decision: PretradeRiskReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> PretradeRiskReview:
        self._aware(now)
        normalized = PretradeRiskReviewDecision(decision)
        payload = {
            "evaluation_id": evaluation_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = PretradeRiskReview(
            review_id="PRER-" + pretrade_risk_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self.get_evaluation(evaluation_id)
        if stored is None:
            raise VirtualPretradeRiskRepositoryError("P8F_EVALUATION_NOT_FOUND")
        if (
            normalized is PretradeRiskReviewDecision.APPROVED
            and stored.evidence.status is not PretradeRiskStatus.RISK_PASS
        ):
            raise VirtualPretradeRiskRepositoryError(
                "P8F_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                evaluation_id=evaluation_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def list_reviews(self, evaluation_id: str) -> list[PretradeRiskReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.evaluation_id == evaluation_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_evaluations_for_policy(
        self, policy_id: str
    ) -> list[StoredPretradeRiskEvaluation]:
        rows = (
            await self.session.execute(
                select(EvaluationRow)
                .where(EvaluationRow.policy_id == policy_id)
                .order_by(EvaluationRow.created_at, EvaluationRow.id)
            )
        ).scalars().all()
        stored: list[StoredPretradeRiskEvaluation] = []
        for row in rows:
            item = await self.get_evaluation(row.evaluation_id)
            if item is not None:
                stored.append(item)
        return stored

    async def _evaluation_row(self, evaluation_id: str) -> EvaluationRow | None:
        return await self.session.scalar(
            select(EvaluationRow).where(EvaluationRow.evaluation_id == evaluation_id)
        )

    async def _candidate_rows(self, evaluation_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(CandidateRow)
                .where(CandidateRow.evaluation_id == evaluation_id)
                .order_by(CandidateRow.internal_order_id)
            )
        ).scalars().all()
        return [
            {
                "internal_order_id": row.internal_order_id,
                "client_intent_ref": row.client_intent_ref,
                "symbol": row.symbol,
                "side": row.side,
                "quantity": row.quantity,
                "limit_price_krw": row.limit_price_krw,
                "notional_krw": row.notional_krw,
                "sector": row.sector,
                "strategy_id": row.strategy_id,
                "draft_fingerprint": row.draft_fingerprint,
                "submitted": row.submitted,
            }
            for row in rows
        ]

    async def _check_rows(self, evaluation_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(CheckRow)
                .where(CheckRow.evaluation_id == evaluation_id)
                .order_by(CheckRow.check_name)
            )
        ).scalars().all()
        return [
            {
                "check_name": row.check_name,
                "evaluated": row.evaluated,
                "passed": row.passed,
                "missing_context": row.missing_context,
                "reason_code": row.reason_code,
                "detail": row.detail,
            }
            for row in rows
        ]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> PretradeRiskReview:
        return PretradeRiskReview(
            review_id=row.review_id,
            evaluation_id=row.evaluation_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _aware(value: datetime) -> None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise VirtualPretradeRiskRepositoryError("P8F_TIME_NOT_AWARE")
