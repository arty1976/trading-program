"""Append-only P8I backtest-result and walk-forward evidence repositories."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.backtest.models import BacktestResult
from backend.backtest.walkforward_models import WalkForwardEvidence, WalkForwardStatus
from backend.backtest.persistence_contracts import (
    assert_backtest_result_persistable,
    assert_walkforward_evidence_persistable,
    evaluate_walkforward_persistence_status,
)
from backend.backtest.persistence_models import (
    BacktestPersistenceReceipt,
    StoredBacktestResult,
    StoredWalkForwardEvidence,
    WalkForwardPersistenceReceipt,
    WalkForwardReview,
    WalkForwardReviewDecision,
    backtest_result_columns,
    backtest_result_from_storage_payload,
    backtest_result_storage_payload,
    walkforward_axis_columns,
    walkforward_evidence_columns,
    walkforward_evidence_from_storage_payload,
    walkforward_evidence_storage_payload,
    walkforward_review_fingerprint,
    walkforward_split_columns,
)
from backend.db.models.kis_backtest import (
    KisBacktestResultRecord as ResultRow,
    KisWalkForwardEvidenceRecord as EvidenceRow,
    KisWalkForwardSplitRecord as SplitRow,
    KisWalkForwardSensitivityAxisRecord as AxisRow,
    KisWalkForwardReviewRecord as ReviewRow,
)


KST = ZoneInfo("Asia/Seoul")

_RESULT_COLUMN_KEYS = (
    "result_id",
    "backtest_id",
    "schema_version",
    "status",
    "config_fingerprint",
    "data_fingerprint",
    "output_fingerprint",
    "total_return_pct",
    "cagr",
    "sharpe",
    "sortino",
    "max_drawdown",
    "win_rate",
    "turnover",
    "factor_ic",
    "trade_count",
)
_EVIDENCE_COLUMN_KEYS = (
    "walkforward_id",
    "schema_version",
    "status",
    "split_mode",
    "config_fingerprint",
    "dataset_fingerprint",
    "output_fingerprint",
    "valid_split_count",
    "mean_oos_sharpe",
    "oos_positive_split_ratio",
    "mean_sharpe_degradation_pct",
    "fragile_axis_count",
)
_SPLIT_COLUMN_KEYS = (
    "split_index",
    "train_start",
    "train_end",
    "test_start",
    "test_end",
    "train_result_fingerprint",
    "test_result_fingerprint",
    "is_sharpe",
    "oos_sharpe",
    "sharpe_degradation_pct",
    "oos_positive",
)
_AXIS_COLUMN_KEYS = (
    "parameter_name",
    "fragile",
    "fragile_reason",
    "sharpe_range",
    "total_return_range",
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class BacktestPersistenceRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8I rows."""


class BacktestResultRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_result(
        self, result: BacktestResult, *, now: datetime
    ) -> BacktestPersistenceReceipt:
        _aware(now)
        assert_backtest_result_persistable(result)
        existing = await self._result_row(result.output_fingerprint)
        if existing is not None:
            await self.get_result(result.output_fingerprint)
            return BacktestPersistenceReceipt(
                result_id=result.output_fingerprint,
                backtest_id=result.backtest_id,
                source_status=result.status.value,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            ResultRow(
                result_json=backtest_result_storage_payload(result),
                network_calls=result.network_calls,
                created_at=now,
                **backtest_result_columns(result),
                **_false_flags(result),
            )
        )
        await self.session.flush()
        return BacktestPersistenceReceipt(
            result_id=result.output_fingerprint,
            backtest_id=result.backtest_id,
            source_status=result.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_result(self, result_id: str) -> StoredBacktestResult | None:
        row = await self._result_row(result_id)
        if row is None:
            return None
        try:
            result = backtest_result_from_storage_payload(dict(row.result_json))
            assert_backtest_result_persistable(result)
            columns = backtest_result_columns(result)
            if any(getattr(row, key) != columns[key] for key in _RESULT_COLUMN_KEYS):
                raise ValueError("persisted backtest result column mismatch")
        except Exception as exc:
            raise BacktestPersistenceRepositoryError(
                "P8I_BACKTEST_REPLAY_MISMATCH"
            ) from exc
        return StoredBacktestResult(result=result, persisted_at=_as_kst(row.created_at))

    async def _result_row(self, result_id: str) -> ResultRow | None:
        return await self.session.scalar(
            select(ResultRow).where(ResultRow.result_id == result_id)
        )


class WalkForwardRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_evidence(
        self, evidence: WalkForwardEvidence, *, now: datetime
    ) -> WalkForwardPersistenceReceipt:
        _aware(now)
        assert_walkforward_evidence_persistable(evidence)
        existing = await self._evidence_row(evidence.walkforward_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise BacktestPersistenceRepositoryError(
                    "P8I_WALKFORWARD_FINGERPRINT_CONFLICT"
                )
            await self.get_evidence(evidence.walkforward_id)
            return WalkForwardPersistenceReceipt(
                walkforward_id=evidence.walkforward_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            EvidenceRow(
                evidence_json=walkforward_evidence_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **walkforward_evidence_columns(evidence),
                **_false_flags(evidence),
            )
        )
        await self.session.flush()
        for split in evidence.splits:
            self.session.add(
                SplitRow(walkforward_id=evidence.walkforward_id, created_at=now,
                         **walkforward_split_columns(split))
            )
        for axis in evidence.sensitivity_axes:
            self.session.add(
                AxisRow(walkforward_id=evidence.walkforward_id, created_at=now,
                        **walkforward_axis_columns(axis))
            )
        await self.session.flush()
        return WalkForwardPersistenceReceipt(
            walkforward_id=evidence.walkforward_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_evidence(self, walkforward_id: str) -> StoredWalkForwardEvidence | None:
        row = await self._evidence_row(walkforward_id)
        if row is None:
            return None
        reviews = await self.list_reviews(walkforward_id)
        try:
            evidence = walkforward_evidence_from_storage_payload(dict(row.evidence_json))
            assert_walkforward_evidence_persistable(evidence)
            columns = walkforward_evidence_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in _EVIDENCE_COLUMN_KEYS):
                raise ValueError("persisted evidence column mismatch")
            expected_splits = sorted(
                (walkforward_split_columns(item) for item in evidence.splits),
                key=lambda item: item["split_index"],
            )
            if await self._split_rows(walkforward_id) != expected_splits:
                raise ValueError("persisted split rows mismatch")
            expected_axes = sorted(
                (walkforward_axis_columns(item) for item in evidence.sensitivity_axes),
                key=lambda item: item["parameter_name"],
            )
            if await self._axis_rows(walkforward_id) != expected_axes:
                raise ValueError("persisted sensitivity axis rows mismatch")
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted evidence timestamp mismatch")
        except Exception as exc:
            raise BacktestPersistenceRepositoryError(
                "P8I_WALKFORWARD_REPLAY_MISMATCH"
            ) from exc
        status = evaluate_walkforward_persistence_status(evidence, reviews)
        return StoredWalkForwardEvidence(
            evidence=evidence,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        walkforward_id: str,
        *,
        operator_name: str,
        decision: WalkForwardReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> WalkForwardReview:
        _aware(now)
        normalized = WalkForwardReviewDecision(decision)
        payload = {
            "walkforward_id": walkforward_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = WalkForwardReview(
            review_id="WFRR-" + walkforward_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self.get_evidence(walkforward_id)
        if stored is None:
            raise BacktestPersistenceRepositoryError("P8I_WALKFORWARD_NOT_FOUND")
        if (
            normalized is WalkForwardReviewDecision.APPROVED
            and stored.evidence.status is not WalkForwardStatus.ROBUST
        ):
            raise BacktestPersistenceRepositoryError(
                "P8I_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                walkforward_id=walkforward_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def list_reviews(self, walkforward_id: str) -> list[WalkForwardReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.walkforward_id == walkforward_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_evidences_for_config(
        self, config_fingerprint: str
    ) -> list[StoredWalkForwardEvidence]:
        rows = (
            await self.session.execute(
                select(EvidenceRow)
                .where(EvidenceRow.config_fingerprint == config_fingerprint)
                .order_by(EvidenceRow.created_at, EvidenceRow.id)
            )
        ).scalars().all()
        stored: list[StoredWalkForwardEvidence] = []
        for row in rows:
            item = await self.get_evidence(row.walkforward_id)
            if item is not None:
                stored.append(item)
        return stored

    async def _evidence_row(self, walkforward_id: str) -> EvidenceRow | None:
        return await self.session.scalar(
            select(EvidenceRow).where(EvidenceRow.walkforward_id == walkforward_id)
        )

    async def _split_rows(self, walkforward_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(SplitRow)
                .where(SplitRow.walkforward_id == walkforward_id)
                .order_by(SplitRow.split_index)
            )
        ).scalars().all()
        return [{key: getattr(row, key) for key in _SPLIT_COLUMN_KEYS} for row in rows]

    async def _axis_rows(self, walkforward_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(AxisRow)
                .where(AxisRow.walkforward_id == walkforward_id)
                .order_by(AxisRow.parameter_name)
            )
        ).scalars().all()
        return [{key: getattr(row, key) for key in _AXIS_COLUMN_KEYS} for row in rows]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> WalkForwardReview:
        return WalkForwardReview(
            review_id=row.review_id,
            walkforward_id=row.walkforward_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _false_flags(source: BacktestResult | WalkForwardEvidence) -> dict[str, bool]:
    keys = (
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
    return {key: getattr(source, key) for key in keys}


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise BacktestPersistenceRepositoryError("P8I_TIME_NOT_AWARE")
