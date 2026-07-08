from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_daily_monitoring_persistence_contracts import (
    CandidateDailyMonitoringPersistenceContractError,
    assert_daily_monitoring_rollback_candidate,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.factor_candidate_daily_monitoring_review import (
    submit_daily_monitoring_review,
    summarize_daily_monitoring,
)
from backend.tests.p8y_fixtures import (
    P8Y_NOW,
    breach_summary,
    clear_summary,
    record_summary,
)


pytestmark = pytest.mark.asyncio


async def test_submit_review_and_summarize(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        await submit_daily_monitoring_review(
            session,
            summary.summary_id,
            operator_name="alice",
            decision="ESCALATE",
            reason="escalating breach",
            now=P8Y_NOW,
        )
        await session.commit()
        stored = await CandidateDailyMonitoringRepository(session).get_summary(
            summary.summary_id
        )
    payload = summarize_daily_monitoring(stored)
    assert payload["evidence_status"] == "ROLLBACK_REVIEW_CANDIDATE"
    assert payload["escalated"] is True
    assert payload["rollback_candidate_count"] == 1
    assert payload["ranking_replacement_blocked"] is True
    assert payload["rollback_executed"] is False


async def test_rollback_candidate_contract_holds(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = breach_summary()
        await record_summary(session, summary)
        await submit_daily_monitoring_review(
            session,
            summary.summary_id,
            operator_name="alice",
            decision="ESCALATE",
            reason="escalating breach",
            now=P8Y_NOW,
        )
        await session.commit()
        stored = await CandidateDailyMonitoringRepository(session).get_summary(
            summary.summary_id
        )
    # A rollback-review-candidate summary satisfies the downstream contract.
    assert_daily_monitoring_rollback_candidate(stored)


async def test_clear_summary_not_a_rollback_candidate(p8y_database):
    async with p8y_database["factory"]() as session:
        summary = clear_summary()
        await record_summary(session, summary)
        await session.commit()
        stored = await CandidateDailyMonitoringRepository(session).get_summary(
            summary.summary_id
        )
    with pytest.raises(CandidateDailyMonitoringPersistenceContractError) as exc:
        assert_daily_monitoring_rollback_candidate(stored)
    assert "ROLLBACK_NOT_READY" in str(exc.value)
