"""Append-only P8Y candidate daily monitoring repository with replay parity.

The repository persists the P8X ``DailyCaptureMonitoringSummary`` to five
append-only tables and, on read, reconstructs the summary from the stored JSON,
revalidates it, checks every denormalised column against the reconstruction, and
independently replays the per-day status counts and the aggregate monitoring
status from the stored entry rows. It also re-derives the incident rows from the
entries and checks them against what was stored. Any drift fails closed. Nothing
here submits an order, drafts an OMS payload, runs a P8U rollback, or replaces
the production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.kis_candidate_daily_monitoring import (
    KisCandidateDailyMonitoringSummaryRecord as SummaryRow,
    KisCandidateDailyMonitoringEntryRecord as EntryRow,
    KisCandidateDailyMonitoringIncidentRecord as IncidentRow,
    KisCandidateDailyMonitoringReviewRecord as ReviewRow,
    KisCandidateDailyMonitoringRollbackCandidateRecord as RollbackRow,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
    TradingDayCaptureStatus,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_contracts import (
    assert_daily_monitoring_persistable,
    assert_rollback_candidate_safe,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringPersistenceReceipt,
    DailyMonitoringReview,
    DailyMonitoringReviewDecision,
    RankingRollbackReviewCandidate,
    StoredDailyMonitoringSummary,
    daily_monitoring_entry_columns,
    daily_monitoring_false_flags,
    daily_monitoring_from_storage_payload,
    daily_monitoring_incident_columns,
    daily_monitoring_review_fingerprint,
    daily_monitoring_rollback_candidate_columns,
    daily_monitoring_storage_payload,
    daily_monitoring_summary_columns,
    incident_entries,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    DailyMonitoringReviewPolicy,
    build_rollback_review_candidate,
    evaluate_daily_monitoring_status,
)


KST = ZoneInfo("Asia/Seoul")

_ENTRY_COLUMN_KEYS = (
    "as_of_date",
    "status",
    "capture_id",
    "comparison_report_id",
    "comparison_status",
    "legacy_capture_source",
    "reason_code",
    "detail",
    "entry_fingerprint",
)

_INCIDENT_COLUMN_KEYS = (
    "as_of_date",
    "incident_type",
    "reason_code",
    "detail",
    "capture_id",
    "comparison_report_id",
    "entry_fingerprint",
    "incident_fingerprint",
)

# Denormalised count columns mapped to the trading-day status they count.
_COUNT_COLUMNS = {
    "planned_count": TradingDayCaptureStatus.PLANNED,
    "captured_count": TradingDayCaptureStatus.CAPTURED,
    "breach_count": TradingDayCaptureStatus.BREACH_FLAGGED,
    "skipped_duplicate_count": TradingDayCaptureStatus.SKIPPED_DUPLICATE,
    "missing_count": TradingDayCaptureStatus.MISSING,
    "shadow_inactive_count": TradingDayCaptureStatus.SHADOW_INACTIVE,
    "failed_count": TradingDayCaptureStatus.FAILED,
}

_ATTENTION_STATUS_VALUES = frozenset(
    {
        TradingDayCaptureStatus.MISSING.value,
        TradingDayCaptureStatus.SHADOW_INACTIVE.value,
        TradingDayCaptureStatus.FAILED.value,
    }
)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


class CandidateDailyMonitoringRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8Y monitoring rows."""


class CandidateDailyMonitoringRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_summary(
        self,
        summary: DailyCaptureMonitoringSummary,
        *,
        now: datetime,
    ) -> DailyMonitoringPersistenceReceipt:
        _aware(now)
        assert_daily_monitoring_persistable(summary)
        existing = await self._summary_row(summary.summary_id)
        if existing is not None:
            if existing.output_fingerprint != summary.output_fingerprint:
                raise CandidateDailyMonitoringRepositoryError(
                    "P8Y_SUMMARY_FINGERPRINT_CONFLICT"
                )
            await self.get_summary(summary.summary_id)
            return DailyMonitoringPersistenceReceipt(
                summary_id=summary.summary_id,
                output_fingerprint=summary.output_fingerprint,
                monitoring_status=summary.monitoring_status.value,
                stored=False,
                idempotent=True,
            )
        self.session.add(
            SummaryRow(
                summary_json=daily_monitoring_storage_payload(summary),
                network_calls=summary.network_calls,
                generated_at=summary.generated_at,
                created_at=now,
                **daily_monitoring_summary_columns(summary),
                **daily_monitoring_false_flags(summary),
            )
        )
        await self.session.flush()
        for entry in summary.entries:
            self.session.add(
                EntryRow(
                    summary_id=summary.summary_id,
                    created_at=now,
                    **daily_monitoring_entry_columns(entry),
                )
            )
        for entry in incident_entries(summary):
            self.session.add(
                IncidentRow(
                    summary_id=summary.summary_id,
                    created_at=now,
                    **daily_monitoring_incident_columns(entry),
                )
            )
        await self.session.flush()
        return DailyMonitoringPersistenceReceipt(
            summary_id=summary.summary_id,
            output_fingerprint=summary.output_fingerprint,
            monitoring_status=summary.monitoring_status.value,
            stored=True,
            idempotent=False,
        )

    async def get_summary(
        self,
        summary_id: str,
        *,
        policy: DailyMonitoringReviewPolicy | None = None,
    ) -> StoredDailyMonitoringSummary | None:
        row = await self._summary_row(summary_id)
        if row is None:
            return None
        reviews = await self.list_reviews(summary_id)
        candidates = await self.list_rollback_candidates(summary_id)
        try:
            summary = daily_monitoring_from_storage_payload(dict(row.summary_json))
            assert_daily_monitoring_persistable(summary)
            columns = daily_monitoring_summary_columns(summary)
            if any(getattr(row, key) != columns[key] for key in columns):
                raise ValueError("persisted summary column mismatch")
            expected_entries = sorted(
                (daily_monitoring_entry_columns(e) for e in summary.entries),
                key=lambda r: r["as_of_date"],
            )
            day_rows = await self._entry_rows(summary_id)
            if day_rows != expected_entries:
                raise ValueError("persisted entry mismatch")
            expected_incidents = sorted(
                (daily_monitoring_incident_columns(e) for e in incident_entries(summary)),
                key=lambda r: r["as_of_date"],
            )
            if await self._incident_rows(summary_id) != expected_incidents:
                raise ValueError("persisted incident mismatch")
            self._assert_replay_parity(row, day_rows)
            for candidate in candidates:
                assert_rollback_candidate_safe(candidate)
                if candidate.summary_id != summary_id:
                    raise ValueError("rollback candidate summary mismatch")
            if _as_kst(row.generated_at) != summary.generated_at.astimezone(KST):
                raise ValueError("persisted summary timestamp mismatch")
        except Exception as exc:
            raise CandidateDailyMonitoringRepositoryError(
                "P8Y_SUMMARY_REPLAY_MISMATCH"
            ) from exc
        status = evaluate_daily_monitoring_status(summary, reviews, policy=policy)
        return StoredDailyMonitoringSummary(
            summary=summary,
            reviews=reviews,
            rollback_candidates=candidates,
            evidence_status=status,
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        summary_id: str,
        *,
        operator_name: str,
        decision: DailyMonitoringReviewDecision | str,
        reason: str,
        now: datetime,
        policy: DailyMonitoringReviewPolicy | None = None,
    ) -> DailyMonitoringReview:
        _aware(now)
        normalized = DailyMonitoringReviewDecision(decision)
        payload = {
            "summary_id": summary_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = DailyMonitoringReview(
            review_id="DMRR-" + daily_monitoring_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self.get_summary(summary_id, policy=policy)
        if stored is None:
            raise CandidateDailyMonitoringRepositoryError("P8Y_SUMMARY_NOT_FOUND")
        if (
            normalized is DailyMonitoringReviewDecision.ESCALATE
            and stored.summary.monitoring_status.value
            not in (
                "MONITORING_BREACH_FLAGGED",
                "MONITORING_ATTENTION",
            )
        ):
            raise CandidateDailyMonitoringRepositoryError("P8Y_SUMMARY_NOT_ESCALATABLE")
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                summary_id=summary_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        if normalized is DailyMonitoringReviewDecision.ESCALATE:
            candidate = build_rollback_review_candidate(
                stored.summary, review, now=now, policy=policy
            )
            if candidate is not None:
                await self._record_rollback_candidate(candidate, now=now)
        return review

    async def _record_rollback_candidate(
        self,
        candidate: RankingRollbackReviewCandidate,
        *,
        now: datetime,
    ) -> None:
        assert_rollback_candidate_safe(candidate)
        existing = await self.session.scalar(
            select(RollbackRow).where(RollbackRow.candidate_id == candidate.candidate_id)
        )
        if existing is not None:
            return
        self.session.add(
            RollbackRow(
                created_at=now,
                generated_at=candidate.generated_at,
                **daily_monitoring_rollback_candidate_columns(candidate),
            )
        )
        await self.session.flush()

    async def list_reviews(self, summary_id: str) -> list[DailyMonitoringReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.summary_id == summary_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        return [self._review_from_row(row) for row in rows]

    async def list_rollback_candidates(
        self, summary_id: str
    ) -> list[RankingRollbackReviewCandidate]:
        rows = (
            await self.session.execute(
                select(RollbackRow)
                .where(RollbackRow.summary_id == summary_id)
                .order_by(RollbackRow.generated_at, RollbackRow.id)
            )
        ).scalars().all()
        return [self._candidate_from_row(row) for row in rows]

    async def list_summaries_for_date(
        self,
        plan_end_date: date,
        *,
        policy: DailyMonitoringReviewPolicy | None = None,
    ) -> list[StoredDailyMonitoringSummary]:
        rows = (
            await self.session.execute(
                select(SummaryRow)
                .where(SummaryRow.plan_end_date == plan_end_date)
                .order_by(SummaryRow.created_at, SummaryRow.id)
            )
        ).scalars().all()
        stored: list[StoredDailyMonitoringSummary] = []
        for row in rows:
            item = await self.get_summary(row.summary_id, policy=policy)
            if item is not None:
                stored.append(item)
        return stored

    def _assert_replay_parity(self, row: SummaryRow, day_rows: list[dict]) -> None:
        # Independently replay the per-status counts from the stored entry rows.
        counts = {status.value: 0 for status in TradingDayCaptureStatus}
        for entry in day_rows:
            counts[entry["status"]] += 1
        for column, status in _COUNT_COLUMNS.items():
            if getattr(row, column) != counts[status.value]:
                raise ValueError("replayed status count mismatch")
        if len(day_rows) != row.expected_day_count:
            raise ValueError("replayed entry count mismatch")
        # Independently replay the aggregate monitoring status.
        if row.monitoring_status != _replay_monitoring_status(row.run_mode, counts):
            raise ValueError("replayed monitoring status mismatch")

    async def _summary_row(self, summary_id: str) -> SummaryRow | None:
        return await self.session.scalar(
            select(SummaryRow).where(SummaryRow.summary_id == summary_id)
        )

    async def _entry_rows(self, summary_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(EntryRow)
                .where(EntryRow.summary_id == summary_id)
                .order_by(EntryRow.as_of_date)
            )
        ).scalars().all()
        return [{key: getattr(row, key) for key in _ENTRY_COLUMN_KEYS} for row in rows]

    async def _incident_rows(self, summary_id: str) -> list[dict]:
        rows = (
            await self.session.execute(
                select(IncidentRow)
                .where(IncidentRow.summary_id == summary_id)
                .order_by(IncidentRow.as_of_date)
            )
        ).scalars().all()
        return [
            {key: getattr(row, key) for key in _INCIDENT_COLUMN_KEYS} for row in rows
        ]

    @staticmethod
    def _review_from_row(row: ReviewRow) -> DailyMonitoringReview:
        return DailyMonitoringReview(
            review_id=row.review_id,
            summary_id=row.summary_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _candidate_from_row(row: RollbackRow) -> RankingRollbackReviewCandidate:
        return RankingRollbackReviewCandidate(
            candidate_id=row.candidate_id,
            summary_id=row.summary_id,
            activation_transition_id=row.activation_transition_id,
            adoption_id=row.adoption_id,
            source_gate_id=row.source_gate_id,
            escalation_review_id=row.escalation_review_id,
            operator_name=row.operator_name,
            trigger_monitoring_status=row.trigger_monitoring_status,
            breach_count=row.breach_count,
            missing_count=row.missing_count,
            failed_count=row.failed_count,
            shadow_inactive_count=row.shadow_inactive_count,
            reason_codes=list(row.reason_codes),
            generated_at=_as_kst(row.generated_at),
            output_fingerprint=row.output_fingerprint,
        )


def _replay_monitoring_status(run_mode: str, counts: dict[str, int]) -> str:
    if run_mode == "PLAN":
        return "MONITORING_PLANNED"
    present = {status for status, count in counts.items() if count > 0}
    if present & _ATTENTION_STATUS_VALUES:
        return "MONITORING_ATTENTION"
    if counts[TradingDayCaptureStatus.BREACH_FLAGGED.value] > 0:
        return "MONITORING_BREACH_FLAGGED"
    return "MONITORING_OK"


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise CandidateDailyMonitoringRepositoryError("P8Y_TIME_NOT_AWARE")
