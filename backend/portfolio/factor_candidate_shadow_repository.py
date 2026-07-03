"""Append-only P8O candidate shadow persistence and rollout review repository."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_candidate_shadow import (
    KisCandidateShadowReviewRecord as ReviewRecord,
    KisCandidateShadowRowRecord as ShadowRowRecord,
    KisCandidateShadowSectorShiftRecord as SectorRecord,
    KisCandidateShadowValidationRecord as ValidationRecord,
)
from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_contracts import (
    assert_candidate_shadow_persistable,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateMovement,
    CandidateShadowPersistenceReceipt,
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    CandidateShadowRolloutPolicy,
    CandidateShadowSectorShift,
    CandidateShadowStoredRow,
    StoredCandidateShadowValidation,
    candidate_shadow_from_storage_payload,
    candidate_shadow_review_fingerprint,
    candidate_shadow_row_columns,
    candidate_shadow_sector_columns,
    candidate_shadow_storage_payload,
    candidate_shadow_summary_columns,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    evaluate_candidate_shadow_rollout,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)


KST = ZoneInfo("Asia/Seoul")
_SUMMARY_KEYS = (
    "shadow_validation_id",
    "schema_version",
    "status",
    "adoption_id",
    "policy_fingerprint",
    "candidate_evidence_id",
    "as_of_date",
    "candidate_count",
    "changed_symbol_count",
    "top_n",
    "top_n_overlap_count",
    "top_n_overlap_ratio",
    "max_abs_score_delta",
    "max_abs_rank_delta",
    "mean_abs_score_delta",
    "mean_abs_rank_delta",
    "sector_shift_count",
    "input_fingerprint",
    "legacy_output_fingerprint",
    "adopted_output_fingerprint",
    "output_fingerprint",
)
_FALSE_KEYS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
)


class CandidateShadowRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8O records."""


class CandidateShadowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_validation(
        self,
        evidence: FactorCandidateShadowEvidence,
        *,
        now: datetime,
    ) -> CandidateShadowPersistenceReceipt:
        _aware(now)
        rows, shifts = assert_candidate_shadow_persistable(evidence)
        existing = await self._validation_row(evidence.validation_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise CandidateShadowRepositoryError(
                    "P8O_SHADOW_VALIDATION_FINGERPRINT_CONFLICT"
                )
            await self.get_validation(evidence.validation_id)
            return CandidateShadowPersistenceReceipt(
                shadow_validation_id=evidence.validation_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ValidationRecord(
                evidence_json=candidate_shadow_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **candidate_shadow_summary_columns(evidence),
                **{key: getattr(evidence, key) for key in _FALSE_KEYS},
            )
        )
        await self.session.flush()
        for row in rows:
            self.session.add(
                ShadowRowRecord(
                    shadow_validation_id=evidence.validation_id,
                    created_at=now,
                    **candidate_shadow_row_columns(row),
                )
            )
        for shift in shifts:
            self.session.add(
                SectorRecord(
                    shadow_validation_id=evidence.validation_id,
                    created_at=now,
                    **candidate_shadow_sector_columns(shift),
                )
            )
        await self.session.flush()
        return CandidateShadowPersistenceReceipt(
            shadow_validation_id=evidence.validation_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_validation(
        self,
        shadow_validation_id: str,
        *,
        rollout_policy: CandidateShadowRolloutPolicy | None = None,
    ) -> StoredCandidateShadowValidation | None:
        record = await self._validation_row(shadow_validation_id)
        if record is None:
            return None
        policy = rollout_policy or CandidateShadowRolloutPolicy()
        try:
            evidence = candidate_shadow_from_storage_payload(dict(record.evidence_json))
            rows, row_times = await self._shadow_rows(shadow_validation_id)
            shifts, shift_times = await self._sector_rows(shadow_validation_id)
            assert_candidate_shadow_persistable(
                evidence,
                expected_rows=rows,
                expected_sector_shifts=shifts,
            )
            columns = candidate_shadow_summary_columns(evidence)
            if any(getattr(record, key) != columns[key] for key in _SUMMARY_KEYS):
                raise ValueError("candidate shadow summary column mismatch")
            if any(getattr(record, key) != getattr(evidence, key) for key in _FALSE_KEYS):
                raise ValueError("candidate shadow safety flag mismatch")
            if _instant(record.generated_at) != _instant(evidence.generated_at):
                raise ValueError("candidate shadow generated timestamp mismatch")
            parent_time = _instant(record.created_at)
            if any(value != parent_time for value in (*row_times, *shift_times)):
                raise ValueError("candidate shadow child timestamp mismatch")
        except Exception as exc:
            raise CandidateShadowRepositoryError(
                "P8O_SHADOW_VALIDATION_REPLAY_MISMATCH"
            ) from exc

        reviews = await self.list_reviews(shadow_validation_id)
        rollout_status, reason_codes = evaluate_candidate_shadow_rollout(
            evidence, reviews, policy
        )
        return StoredCandidateShadowValidation(
            evidence=evidence,
            rows=rows,
            sector_shifts=shifts,
            reviews=reviews,
            rollout_policy=policy,
            rollout_status=rollout_status,
            rollout_reason_codes=reason_codes,
            persisted_at=_as_kst(record.created_at),
            candidate_ranking_apply_allowed=False,
            target_weight_generation_allowed=False,
            order_intent_generation_allowed=False,
        )

    async def list_validations(
        self,
        *,
        start_date: date,
        end_date: date,
        rollout_policy: CandidateShadowRolloutPolicy | None = None,
    ) -> list[StoredCandidateShadowValidation]:
        """Return replay-verified P8O evidence in a closed date window."""
        if end_date < start_date:
            raise CandidateShadowRepositoryError("P8O_INVALID_DATE_WINDOW")
        records = (
            await self.session.execute(
                select(ValidationRecord)
                .where(
                    ValidationRecord.as_of_date >= start_date,
                    ValidationRecord.as_of_date <= end_date,
                )
                .order_by(
                    ValidationRecord.as_of_date,
                    ValidationRecord.shadow_validation_id,
                )
            )
        ).scalars().all()
        result: list[StoredCandidateShadowValidation] = []
        for record in records:
            restored = await self.get_validation(
                record.shadow_validation_id,
                rollout_policy=rollout_policy,
            )
            if restored is None:
                raise CandidateShadowRepositoryError(
                    "P8O_SHADOW_VALIDATION_REPLAY_MISMATCH"
                )
            result.append(restored)
        return result

    async def record_review(
        self,
        shadow_validation_id: str,
        *,
        operator_name: str,
        decision: CandidateShadowReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> CandidateShadowReview:
        _aware(now)
        normalized = CandidateShadowReviewDecision(decision)
        payload = {
            "shadow_validation_id": shadow_validation_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = CandidateShadowReview(
            review_id="CSRR-" + candidate_shadow_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRecord).where(ReviewRecord.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_record(existing)
        stored = await self.get_validation(shadow_validation_id)
        if stored is None:
            raise CandidateShadowRepositoryError("P8O_SHADOW_VALIDATION_NOT_FOUND")
        if (
            normalized is CandidateShadowReviewDecision.APPROVED
            and stored.evidence.status is not FactorEngineValidationStatus.SHADOW_VALIDATED
        ):
            raise CandidateShadowRepositoryError(
                "P8O_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRecord(
                review_id=review.review_id,
                shadow_validation_id=shadow_validation_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def list_reviews(self, shadow_validation_id: str) -> list[CandidateShadowReview]:
        records = (
            await self.session.execute(
                select(ReviewRecord)
                .where(ReviewRecord.shadow_validation_id == shadow_validation_id)
                .order_by(ReviewRecord.reviewed_at, ReviewRecord.id)
            )
        ).scalars().all()
        try:
            return [self._review_from_record(record) for record in records]
        except Exception as exc:
            raise CandidateShadowRepositoryError("P8O_REVIEW_REPLAY_MISMATCH") from exc

    async def _validation_row(self, shadow_validation_id: str) -> ValidationRecord | None:
        return await self.session.scalar(
            select(ValidationRecord).where(
                ValidationRecord.shadow_validation_id == shadow_validation_id
            )
        )

    async def _shadow_rows(
        self, shadow_validation_id: str
    ) -> tuple[list[CandidateShadowStoredRow], list[str]]:
        records = (
            await self.session.execute(
                select(ShadowRowRecord)
                .where(ShadowRowRecord.shadow_validation_id == shadow_validation_id)
                .order_by(ShadowRowRecord.symbol)
            )
        ).scalars().all()
        rows = [
            CandidateShadowStoredRow(
                symbol=record.symbol,
                sector=record.sector,
                legacy_score=record.legacy_score,
                adopted_score=record.adopted_score,
                score_delta=record.score_delta,
                legacy_rank=record.legacy_rank,
                adopted_rank=record.adopted_rank,
                rank_delta=record.rank_delta,
                legacy_in_top_n=record.legacy_in_top_n,
                adopted_in_top_n=record.adopted_in_top_n,
                movement=CandidateMovement(record.movement),
                row_fingerprint=record.row_fingerprint,
            )
            for record in records
        ]
        return rows, [_instant(record.created_at) for record in records]

    async def _sector_rows(
        self, shadow_validation_id: str
    ) -> tuple[list[CandidateShadowSectorShift], list[str]]:
        records = (
            await self.session.execute(
                select(SectorRecord)
                .where(SectorRecord.shadow_validation_id == shadow_validation_id)
                .order_by(SectorRecord.sector)
            )
        ).scalars().all()
        shifts = [
            CandidateShadowSectorShift(
                sector=record.sector,
                legacy_top_n_count=record.legacy_top_n_count,
                adopted_top_n_count=record.adopted_top_n_count,
                count_delta=record.count_delta,
                shift_fingerprint=record.shift_fingerprint,
            )
            for record in records
        ]
        return shifts, [_instant(record.created_at) for record in records]

    @staticmethod
    def _review_from_record(record: ReviewRecord) -> CandidateShadowReview:
        return CandidateShadowReview(
            review_id=record.review_id,
            shadow_validation_id=record.shadow_validation_id,
            operator_name=record.operator_name,
            decision=record.decision,
            reason=record.reason,
            reviewed_at=_as_kst(record.reviewed_at),
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise CandidateShadowRepositoryError("P8O_TIME_NOT_AWARE")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


def _instant(value: datetime) -> str:
    return _as_kst(value).isoformat()
