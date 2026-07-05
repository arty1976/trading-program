"""Append-only P8S candidate canary execution repository with replay parity.

The repository persists P8R ``CandidateScoringCanaryExecutionEvidence`` to four
append-only tables and, on read, reconstructs the evidence from the stored JSON,
revalidates it, checks every denormalised column against the reconstructed
evidence, and recomputes the aggregate breach summary from the stored daily and
rollback-rule rows using the P8R runner's own aggregation. Any drift fails
closed. Nothing here submits an order, drafts an OMS payload, or replaces the
production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_candidate_canary_execution import (
    KisCandidateCanaryExecutionRecord as ExecutionRow,
    KisCandidateCanaryExecutionDayRecord as DayRow,
    KisCandidateCanaryExecutionRollbackRuleRecord as RuleRow,
    KisCandidateCanaryExecutionReviewRecord as ReviewRow,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_contracts import (
    assert_candidate_canary_execution_persistable,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceReceipt,
    CandidateCanaryExecutionReview,
    CandidateCanaryExecutionReviewDecision,
    StoredCandidateCanaryExecution,
    canary_execution_columns,
    canary_execution_day_columns,
    canary_execution_false_flags,
    canary_execution_from_storage_payload,
    canary_execution_rule_columns,
    canary_execution_storage_payload,
    candidate_canary_execution_review_fingerprint,
)
from backend.portfolio.factor_candidate_canary_execution_review_rules import (
    CandidateCanaryExecutionReviewPolicy,
    evaluate_canary_execution_status,
)
from backend.portfolio.factor_candidate_canary_execution_runner import (
    _aggregate,
    _rule_summary,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateCanaryExecutionStatus,
)


KST = ZoneInfo("Asia/Seoul")

_EXECUTION_COLUMN_KEYS = (
    "execution_id",
    "schema_version",
    "status",
    "source_plan_id",
    "source_plan_output_fingerprint",
    "adoption_id",
    "policy_fingerprint",
    "start_date",
    "end_date",
    "observation_day_count",
    "breach_day_count",
    "breach_day_ratio",
    "replay_parity_failure_count",
    "mean_top_n_overlap_ratio",
    "worst_top_n_overlap_ratio",
    "mean_rank_delta",
    "worst_rank_delta",
    "mean_churn_ratio",
    "worst_churn_ratio",
    "output_fingerprint",
)

_DAY_COLUMN_KEYS = (
    "as_of_date",
    "candidate_fingerprint",
    "legacy_output_fingerprint",
    "adopted_output_fingerprint",
    "top_n_overlap_ratio",
    "top_n_drift_ratio",
    "mean_rank_delta",
    "max_rank_delta",
    "sector_shift_count",
    "daily_churn_ratio",
    "replay_parity_passed",
    "breach_detected",
    "breach_reason_codes",
    "rollback_rule_results",
    "observation_fingerprint",
)

_RULE_COLUMN_KEYS = (
    "rule_id",
    "metric",
    "evaluation_count",
    "breach_count",
    "breach_day_ratio",
)

_AGGREGATE_METRIC_KEYS = (
    "observation_day_count",
    "breach_day_count",
    "breach_day_ratio",
    "replay_parity_failure_count",
    "mean_top_n_overlap_ratio",
    "worst_top_n_overlap_ratio",
    "mean_rank_delta",
    "worst_rank_delta",
    "mean_churn_ratio",
    "worst_churn_ratio",
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class CandidateCanaryExecutionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8S execution rows."""


class CandidateCanaryExecutionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_evidence(
        self,
        evidence: CandidateScoringCanaryExecutionEvidence,
        *,
        now: datetime,
    ) -> CandidateCanaryExecutionPersistenceReceipt:
        _aware(now)
        assert_candidate_canary_execution_persistable(evidence)
        existing = await self._execution_row(evidence.execution_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise CandidateCanaryExecutionRepositoryError(
                    "P8S_EXECUTION_FINGERPRINT_CONFLICT"
                )
            await self.get_execution(evidence.execution_id)
            return CandidateCanaryExecutionPersistenceReceipt(
                execution_id=evidence.execution_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            ExecutionRow(
                evidence_json=canary_execution_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **canary_execution_columns(evidence),
                **canary_execution_false_flags(evidence),
            )
        )
        await self.session.flush()
        for observation in evidence.daily_observations:
            self.session.add(
                DayRow(
                    execution_id=evidence.execution_id,
                    created_at=now,
                    **canary_execution_day_columns(observation),
                )
            )
        for summary in evidence.aggregate_rollback_rule_summary:
            self.session.add(
                RuleRow(
                    execution_id=evidence.execution_id,
                    created_at=now,
                    **canary_execution_rule_columns(summary),
                )
            )
        await self.session.flush()
        return CandidateCanaryExecutionPersistenceReceipt(
            execution_id=evidence.execution_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_execution(
        self,
        execution_id: str,
        *,
        policy: CandidateCanaryExecutionReviewPolicy | None = None,
    ) -> StoredCandidateCanaryExecution | None:
        row = await self._execution_row(execution_id)
        if row is None:
            return None
        reviews = await self.list_reviews(execution_id)
        try:
            evidence = canary_execution_from_storage_payload(dict(row.evidence_json))
            assert_candidate_canary_execution_persistable(evidence)
            columns = canary_execution_columns(evidence)
            if any(
                getattr(row, key) != columns[key] for key in _EXECUTION_COLUMN_KEYS
            ):
                raise ValueError("persisted execution column mismatch")
            expected_days = sorted(
                (canary_execution_day_columns(o) for o in evidence.daily_observations),
                key=lambda r: r["as_of_date"],
            )
            if await self._day_rows(execution_id) != expected_days:
                raise ValueError("persisted daily observation mismatch")
            expected_rules = sorted(
                (
                    canary_execution_rule_columns(r)
                    for r in evidence.aggregate_rollback_rule_summary
                ),
                key=lambda r: r["rule_id"],
            )
            if await self._rule_rows(execution_id) != expected_rules:
                raise ValueError("persisted rollback rule mismatch")
            self._assert_aggregate_parity(evidence)
            if _as_kst(row.generated_at) != evidence.generated_at.astimezone(KST):
                raise ValueError("persisted execution timestamp mismatch")
        except Exception as exc:
            raise CandidateCanaryExecutionRepositoryError(
                "P8S_EXECUTION_REPLAY_MISMATCH"
            ) from exc
        status = evaluate_canary_execution_status(evidence, reviews, policy=policy)
        return StoredCandidateCanaryExecution(
            evidence=evidence,
            reviews=reviews,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        execution_id: str,
        *,
        operator_name: str,
        decision: CandidateCanaryExecutionReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> CandidateCanaryExecutionReview:
        _aware(now)
        normalized = CandidateCanaryExecutionReviewDecision(decision)
        payload = {
            "execution_id": execution_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = CandidateCanaryExecutionReview(
            review_id="CCRR-"
            + candidate_canary_execution_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self.get_execution(execution_id)
        if stored is None:
            raise CandidateCanaryExecutionRepositoryError("P8S_EXECUTION_NOT_FOUND")
        if (
            normalized is CandidateCanaryExecutionReviewDecision.APPROVED
            and stored.evidence.status
            is not CandidateCanaryExecutionStatus.CANARY_OBSERVED
        ):
            raise CandidateCanaryExecutionRepositoryError(
                "P8S_SOURCE_NOT_REVIEW_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                execution_id=execution_id,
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
        self, execution_id: str
    ) -> list[CandidateCanaryExecutionReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.execution_id == execution_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_executions_for_date(
        self,
        end_date: date,
        *,
        policy: CandidateCanaryExecutionReviewPolicy | None = None,
    ) -> list[StoredCandidateCanaryExecution]:
        rows = (
            await self.session.execute(
                select(ExecutionRow)
                .where(ExecutionRow.end_date == end_date)
                .order_by(ExecutionRow.created_at, ExecutionRow.id)
            )
        ).scalars().all()
        stored: list[StoredCandidateCanaryExecution] = []
        for row in rows:
            item = await self.get_execution(row.execution_id, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    def _assert_aggregate_parity(
        self, evidence: CandidateScoringCanaryExecutionEvidence
    ) -> None:
        replay_metrics = _aggregate(evidence.daily_observations)
        for key in _AGGREGATE_METRIC_KEYS:
            if replay_metrics[key] != getattr(evidence, key):
                raise ValueError("replayed aggregate metric mismatch")
        replay_rules = _rule_summary(evidence.daily_observations)
        if [_rule_key(r) for r in replay_rules] != [
            _rule_key(r) for r in evidence.aggregate_rollback_rule_summary
        ]:
            raise ValueError("replayed rollback rule summary mismatch")

    async def _execution_row(self, execution_id: str) -> ExecutionRow | None:
        return await self.session.scalar(
            select(ExecutionRow).where(ExecutionRow.execution_id == execution_id)
        )

    async def _day_rows(self, execution_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(DayRow)
                .where(DayRow.execution_id == execution_id)
                .order_by(DayRow.as_of_date)
            )
        ).scalars().all()
        return [
            {key: getattr(row, key) for key in _DAY_COLUMN_KEYS} for row in rows
        ]

    async def _rule_rows(self, execution_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(RuleRow)
                .where(RuleRow.execution_id == execution_id)
                .order_by(RuleRow.rule_id)
            )
        ).scalars().all()
        return [
            {key: getattr(row, key) for key in _RULE_COLUMN_KEYS} for row in rows
        ]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> CandidateCanaryExecutionReview:
        return CandidateCanaryExecutionReview(
            review_id=row.review_id,
            execution_id=row.execution_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )


def _rule_key(summary) -> tuple:
    return (
        summary.rule_id,
        summary.metric,
        summary.evaluation_count,
        summary.breach_count,
        summary.breach_day_ratio,
    )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise CandidateCanaryExecutionRepositoryError("P8S_TIME_NOT_AWARE")
