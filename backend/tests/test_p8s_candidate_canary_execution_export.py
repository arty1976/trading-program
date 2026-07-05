from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_export import (
    export_stored_candidate_canary_execution_json,
    render_stored_candidate_canary_execution_markdown,
)
from backend.portfolio.factor_candidate_canary_execution_repository import (
    CandidateCanaryExecutionRepository,
)
from backend.portfolio.factor_candidate_canary_execution_review import (
    submit_candidate_canary_execution_review,
)
from backend.tests.p8s_execution_fixtures import (
    P8S_NOW,
    breached_evidence,
    observed_evidence,
    record_execution,
)


pytestmark = pytest.mark.asyncio


async def test_export_json_has_persistence_block(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        await submit_candidate_canary_execution_review(
            session,
            evidence.execution_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=P8S_NOW,
        )
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    payload = export_stored_candidate_canary_execution_json(stored)
    assert "candidate_scoring_canary_execution" in payload
    block = payload["candidate_canary_execution_persistence"]
    assert block["ranking_application_blocked"] is True
    assert block["review_count"] == 1
    assert block["reviews"][0]["decision"] == "APPROVED"


async def test_markdown_states_ranking_blocked(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    markdown = render_stored_candidate_canary_execution_markdown(stored)
    assert "P8S Candidate Canary Execution Persistence Review" in markdown
    assert "does NOT grant candidate ranking" in markdown
    assert "Ranking application stays blocked" in markdown
    assert "## Daily observations" in markdown
    assert "## Aggregate rollback rules" in markdown


async def test_export_no_secret_material(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    payload = export_stored_candidate_canary_execution_json(stored)
    # The payload safety scanner is the real guard; it must pass on the full export.
    assert_candidate_scoring_canary_payload_safe(payload)
    text = json.dumps(payload).lower()
    # No secret VALUES leak (field names like hashkey_allowed are safe flags).
    for token in ("broker_order_id", "appsecret", "access_token", "bearer "):
        assert token not in text
