from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_candidate_daily_monitoring import (
    KisCandidateDailyMonitoringEntryRecord as EntryRow,
    KisCandidateDailyMonitoringIncidentRecord as IncidentRow,
    KisCandidateDailyMonitoringRollbackCandidateRecord as RollbackRow,
    KisCandidateDailyMonitoringSummaryRecord as SummaryRow,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
    CandidateDailyMonitoringRepositoryError,
)
from backend.tests.p8y_fixtures import (
    P8Y_NOW,
    attention_summary,
    breach_summary,
    clear_summary,
    record_summary,
    unbound_breach_summary,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_clear(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = clear_summary()
        receipt = await record_summary(session, summary)
        assert receipt.stored is True
        assert receipt.idempotent is False
        stored = await CandidateDailyMonitoringRepository(session).get_summary(
            summary.summary_id
        )
    assert stored is not None
    assert stored.summary.output_fingerprint == summary.output_fingerprint
    assert stored.evidence_status is Status.MONITORING_CLEAR


async def test_entry_and_incident_rows_persisted(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = attention_summary()
        await record_summary(session, summary)
        entries = (
            await session.execute(
                select(EntryRow).where(EntryRow.summary_id == summary.summary_id)
            )
        ).scalars().all()
        incidents = (
            await session.execute(
                select(IncidentRow).where(IncidentRow.summary_id == summary.summary_id)
            )
        ).scalars().all()
    assert len(entries) == summary.expected_day_count
    # attention_summary has one FAILED + one MISSING day -> two incidents.
    assert {row.incident_type for row in incidents} == {"FAILED", "MISSING"}


async def test_idempotent_re_record(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        receipt = await CandidateDailyMonitoringRepository(session).record_summary(
            summary, now=P8Y_NOW
        )
    assert receipt.stored is False
    assert receipt.idempotent is True


async def test_fingerprint_conflict_fails_closed(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        await session.execute(
            update(SummaryRow)
            .where(SummaryRow.summary_id == summary.summary_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(CandidateDailyMonitoringRepositoryError) as exc:
            await CandidateDailyMonitoringRepository(session).record_summary(
                summary, now=P8Y_NOW
            )
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_replay_parity_detects_count_tamper(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        await session.execute(
            update(SummaryRow)
            .where(SummaryRow.summary_id == summary.summary_id)
            .values(breach_count=0)
        )
        with pytest.raises(CandidateDailyMonitoringRepositoryError) as exc:
            await CandidateDailyMonitoringRepository(session).get_summary(
                summary.summary_id
            )
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_replay_parity_detects_entry_tamper(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        await session.execute(
            update(EntryRow)
            .where(EntryRow.summary_id == summary.summary_id)
            .values(reason_code="TAMPERED")
        )
        with pytest.raises(CandidateDailyMonitoringRepositoryError):
            await CandidateDailyMonitoringRepository(session).get_summary(
                summary.summary_id
            )


async def test_escalate_creates_rollback_candidate(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        repository = CandidateDailyMonitoringRepository(session)
        await repository.record_review(
            summary.summary_id,
            operator_name="alice",
            decision="ESCALATE",
            reason="breach needs rollback review",
            now=P8Y_NOW,
        )
        await session.commit()
        candidates = (
            await session.execute(
                select(RollbackRow).where(RollbackRow.summary_id == summary.summary_id)
            )
        ).scalars().all()
        stored = await repository.get_summary(summary.summary_id)
    assert len(candidates) == 1
    assert candidates[0].proposed_action == "REQUEST_ROLLBACK"
    assert candidates[0].rollback_execution_allowed is False
    assert stored.evidence_status is Status.ROLLBACK_REVIEW_CANDIDATE
    assert len(stored.rollback_candidates) == 1


async def test_escalate_on_unbound_window_creates_no_candidate(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = unbound_breach_summary()
        await record_summary(session, summary)
        repository = CandidateDailyMonitoringRepository(session)
        await repository.record_review(
            summary.summary_id,
            operator_name="alice",
            decision="ESCALATE",
            reason="no binding",
            now=P8Y_NOW,
        )
        await session.commit()
        candidates = (
            await session.execute(
                select(RollbackRow).where(RollbackRow.summary_id == summary.summary_id)
            )
        ).scalars().all()
        stored = await repository.get_summary(summary.summary_id)
    assert candidates == []
    assert stored.evidence_status is Status.ACKNOWLEDGED


async def test_escalate_on_clear_window_rejected(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = clear_summary()
        await record_summary(session, summary)
        repository = CandidateDailyMonitoringRepository(session)
        with pytest.raises(CandidateDailyMonitoringRepositoryError) as exc:
            await repository.record_review(
                summary.summary_id,
                operator_name="alice",
                decision="ESCALATE",
                reason="nothing to escalate",
                now=P8Y_NOW,
            )
    assert "NOT_ESCALATABLE" in str(exc.value)


async def test_review_is_idempotent(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        repository = CandidateDailyMonitoringRepository(session)
        first = await repository.record_review(
            summary.summary_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P8Y_NOW,
        )
        await session.commit()
        second = await repository.record_review(
            summary.summary_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P8Y_NOW,
        )
        reviews = await repository.list_reviews(summary.summary_id)
    assert first.review_id == second.review_id
    assert len(reviews) == 1


async def test_review_on_missing_summary_fails(p8y_database):
    async with p8y_database["factory"]() as session:
        repository = CandidateDailyMonitoringRepository(session)
        with pytest.raises(CandidateDailyMonitoringRepositoryError) as exc:
            await repository.record_review(
                "CDMS-" + "0" * 24,
                operator_name="alice",
                decision="ACK",
                reason="seen",
                now=P8Y_NOW,
            )
    assert "NOT_FOUND" in str(exc.value)


async def test_list_summaries_for_date(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        await session.commit()
        stored = await CandidateDailyMonitoringRepository(
            session
        ).list_summaries_for_date(summary.plan_end_date)
    assert [item.summary.summary_id for item in stored] == [summary.summary_id]
