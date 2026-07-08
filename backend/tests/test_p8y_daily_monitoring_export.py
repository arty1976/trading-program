from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_daily_monitoring_persistence_export import (
    export_stored_daily_monitoring_json,
    render_stored_daily_monitoring_markdown,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.factor_candidate_daily_monitoring_review import (
    submit_daily_monitoring_review,
)
from backend.tests.p8y_fixtures import (
    P8Y_NOW,
    breach_summary,
    record_summary,
)


pytestmark = pytest.mark.asyncio


async def _escalated_stored(session):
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
    return await CandidateDailyMonitoringRepository(session).get_summary(
        summary.summary_id
    )


async def test_export_json_has_blocked_pins_and_candidate(p8y_database):
    async with p8y_database["factory"]() as session:
        stored = await _escalated_stored(session)
    payload = export_stored_daily_monitoring_json(stored)
    block = payload["candidate_daily_monitoring_persistence"]
    assert block["ranking_replacement_blocked"] is True
    assert block["rollback_execution_blocked"] is True
    assert block["evidence_status"] == "ROLLBACK_REVIEW_CANDIDATE"
    assert len(block["rollback_review_candidates"]) == 1
    candidate = block["rollback_review_candidates"][0]
    assert candidate["proposed_action"] == "REQUEST_ROLLBACK"
    assert candidate["rollback_execution_allowed"] is False
    assert candidate["executed"] is False


async def test_export_json_is_secret_safe(p8y_database):
    async with p8y_database["factory"]() as session:
        stored = await _escalated_stored(session)
    text = json.dumps(export_stored_daily_monitoring_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_mentions_no_execution(p8y_database):
    async with p8y_database["factory"]() as session:
        stored = await _escalated_stored(session)
    markdown = render_stored_daily_monitoring_markdown(stored)
    assert "P8Y Candidate Daily Monitoring Persistence Review" in markdown
    assert "REQUEST_ROLLBACK" in markdown
    assert "never executes a rollback" in markdown
