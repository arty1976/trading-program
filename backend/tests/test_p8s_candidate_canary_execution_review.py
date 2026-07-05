from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_canary_execution_persistence_contracts import (
    CandidateCanaryExecutionPersistenceContractError,
    assert_candidate_canary_execution_review_candidate,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_canary_execution_repository import (
    CandidateCanaryExecutionRepository,
)
from backend.portfolio.factor_candidate_canary_execution_review import (
    submit_candidate_canary_execution_review,
    summarize_candidate_canary_execution,
)
from backend.tests.p8s_execution_fixtures import (
    P8S_NOW,
    breached_evidence,
    observed_evidence,
    record_execution,
)


pytestmark = pytest.mark.asyncio


async def test_approval_promotes_to_review_candidate(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        await submit_candidate_canary_execution_review(
            session,
            evidence.execution_id,
            operator_name="alice",
            decision="APPROVED",
            reason="canary observed clean",
            now=P8S_NOW,
        )
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    assert stored is not None
    assert stored.evidence_status is Status.CANARY_REVIEW_CANDIDATE


async def test_rejection_forces_fail(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        await submit_candidate_canary_execution_review(
            session,
            evidence.execution_id,
            operator_name="bob",
            decision="REJECTED",
            reason="not convinced",
            now=P8S_NOW,
        )
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    assert stored is not None
    assert stored.evidence_status is Status.FAIL


async def test_summary_reports_ranking_blocked(p8s_database):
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
    summary = summarize_candidate_canary_execution(stored)
    assert summary["ranking_application_blocked"] is True
    assert summary["approved"] is True
    assert summary["evidence_status"] == Status.CANARY_REVIEW_CANDIDATE.value


async def test_review_candidate_contract_passes_after_approval(p8s_database):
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
    assert_candidate_canary_execution_review_candidate(stored)


async def test_review_candidate_contract_blocks_without_approval(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    with pytest.raises(
        CandidateCanaryExecutionPersistenceContractError, match="DOWNSTREAM_NOT_READY"
    ):
        assert_candidate_canary_execution_review_candidate(stored)


async def test_review_candidate_contract_blocks_breached(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    with pytest.raises(
        CandidateCanaryExecutionPersistenceContractError, match="DOWNSTREAM_NOT_READY"
    ):
        assert_candidate_canary_execution_review_candidate(stored)
