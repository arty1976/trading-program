"""Append-only P8O candidate shadow evidence repository with replay parity."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_contracts import (
    assert_candidate_shadow_persistable,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceReceipt,
    CandidateShadowPersistenceStatus,
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    StoredCandidateShadowEvidence,
    _false_flags,
    candidate_shadow_review_fingerprint,
    compute_sector_shift_data,
    shadow_evidence_from_storage_payload,
    shadow_evidence_storage_payload,
    shadow_row_columns,
    shadow_validation_columns,
    sector_shift_columns,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    CandidateShadowRolloutPolicy,
    evaluate_rollout_status,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)
from backend.db.models.kis_candidate_shadow import (
    KisCandidateShadowValidationRecord as ValidationRow,
    KisCandidateShadowRowRecord as RowRow,
    KisCandidateShadowSectorShiftRecord as ShiftRow,
    KisCandidateShadowReviewRecord as ReviewRow,
)


KST = ZoneInfo("Asia/Seoul")

_VALIDATION_COLUMN_KEYS = (
    "shadow_validation_id",
    "schema_version",
    "status",
    "adoption_id",
    "policy_fingerprint",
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

_ROW_COLUMN_KEYS = (
    "symbol",
    "sector",
    "legacy_score",
    "adopted_score",
    "score_delta",
    "legacy_rank",
    "adopted_rank",
    "rank_delta",
    "legacy_in_top_n",
    "adopted_in_top_n",
    "movement",
    "row_fingerprint",
)

_SHIFT_COLUMN_KEYS = (
    "sector",
    "legacy_top_n_count",
    "adopted_top_n_count",
    "count_delta",
    "shift_fingerprint",
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class CandidateShadowRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8O rows."""


class CandidateShadowRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_evidence(
        self,
        evidence: FactorCandidateShadowEvidence,
        *,
        now: datetime,
    ) -> CandidateShadowPersistenceReceipt:
        _aware(now)
        assert_candidate_shadow_persistable(evidence)
        existing = await self._validation_row(evidence.validation_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise CandidateShadowRepositoryError(
                    "P8O_SHADOW_FINGERPRINT_CONFLICT"
                )
            await self.get_evidence(evidence.validation_id)
            return CandidateShadowPersistenceReceipt(
                shadow_validation_id=evidence.validation_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            ValidationRow(
                evidence_json=shadow_evidence_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **shadow_validation_columns(evidence),
                **_false_flags(evidence),
            )
        )
        await self.session.flush()
        for metric in evidence.symbol_metrics:
            self.session.add(
                RowRow(
                    shadow_validation_id=evidence.validation_id,
                    created_at=now,
                    **shadow_row_columns(metric, top_n=evidence.top_n),
                )
            )
        for shift_data in compute_sector_shift_data(evidence):
            self.session.add(
                ShiftRow(
                    shadow_validation_id=evidence.validation_id,
                    created_at=now,
                    **shift_data,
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

    async def get_evidence(
        self,
        shadow_validation_id: str,
        *,
        policy: CandidateShadowRolloutPolicy | None = None,
    ) -> StoredCandidateShadowEvidence | None:
        row = await self._validation_row(shadow_validation_id)
        if row is None:
            return None
        reviews = await self.list_reviews(shadow_validation_id)
        try:
            evidence = shadow_evidence_from_storage_payload(dict(row.evidence_json))
            assert_candidate_shadow_persistable(evidence)
            columns = shadow_validation_columns(evidence)
            if any(
                getattr(row, key) != columns[key]
                for key in _VALIDATION_COLUMN_KEYS
            ):
                raise ValueError("persisted shadow validation column mismatch")
            expected_rows = sorted(
                (
                    shadow_row_columns(m, top_n=evidence.top_n)
                    for m in evidence.symbol_metrics
                ),
                key=lambda r: r["symbol"],
            )
            if await self._row_rows(shadow_validation_id) != expected_rows:
                raise ValueError("persisted shadow row mismatch")
            expected_shifts = compute_sector_shift_data(evidence)
            if await self._shift_rows(shadow_validation_id) != expected_shifts:
                raise ValueError("persisted sector shift mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted evidence timestamp mismatch")
        except Exception as exc:
            raise CandidateShadowRepositoryError(
                "P8O_SHADOW_REPLAY_MISMATCH"
            ) from exc
        status = evaluate_rollout_status(evidence, reviews, policy=policy)
        return StoredCandidateShadowEvidence(
            evidence=evidence,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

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
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self.get_evidence(shadow_validation_id)
        if stored is None:
            raise CandidateShadowRepositoryError("P8O_SHADOW_NOT_FOUND")
        if (
            normalized is CandidateShadowReviewDecision.APPROVED
            and stored.evidence.status is not FactorEngineValidationStatus.SHADOW_VALIDATED
        ):
            raise CandidateShadowRepositoryError(
                "P8O_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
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

    async def list_reviews(
        self, shadow_validation_id: str
    ) -> list[CandidateShadowReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.shadow_validation_id == shadow_validation_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_evidences_for_date(
        self,
        as_of_date,
        *,
        policy: CandidateShadowRolloutPolicy | None = None,
    ) -> list[StoredCandidateShadowEvidence]:
        rows = (
            await self.session.execute(
                select(ValidationRow)
                .where(ValidationRow.as_of_date == as_of_date)
                .order_by(ValidationRow.created_at, ValidationRow.id)
            )
        ).scalars().all()
        stored: list[StoredCandidateShadowEvidence] = []
        for row in rows:
            item = await self.get_evidence(
                row.shadow_validation_id, policy=policy
            )
            if item is not None:
                stored.append(item)
        return stored

    async def _validation_row(
        self, shadow_validation_id: str
    ) -> ValidationRow | None:
        return await self.session.scalar(
            select(ValidationRow).where(
                ValidationRow.shadow_validation_id == shadow_validation_id
            )
        )

    async def _row_rows(self, shadow_validation_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(RowRow)
                .where(RowRow.shadow_validation_id == shadow_validation_id)
                .order_by(RowRow.symbol)
            )
        ).scalars().all()
        return [
            {key: getattr(row, key) for key in _ROW_COLUMN_KEYS} for row in rows
        ]

    async def _shift_rows(self, shadow_validation_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(ShiftRow)
                .where(ShiftRow.shadow_validation_id == shadow_validation_id)
                .order_by(ShiftRow.sector)
            )
        ).scalars().all()
        return [
            {key: getattr(row, key) for key in _SHIFT_COLUMN_KEYS} for row in rows
        ]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> CandidateShadowReview:
        return CandidateShadowReview(
            review_id=row.review_id,
            shadow_validation_id=row.shadow_validation_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise CandidateShadowRepositoryError("P8O_TIME_NOT_AWARE")
