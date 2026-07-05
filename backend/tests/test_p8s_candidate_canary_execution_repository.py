from __future__ import annotations

import pytest
from sqlalchemy import select

from backend.db.models.kis_candidate_canary_execution import (
    KisCandidateCanaryExecutionRecord,
    KisCandidateCanaryExecutionDayRecord,
    KisCandidateCanaryExecutionRollbackRuleRecord,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus as Status,
    CandidateCanaryExecutionReviewDecision as Decision,
)
from backend.portfolio.factor_candidate_canary_execution_repository import (
    CandidateCanaryExecutionRepository,
    CandidateCanaryExecutionRepositoryError,
)
from backend.tests.p8s_execution_fixtures import (
    P8S_NOW,
    breached_evidence,
    legacy_only_evidence,
    observed_evidence,
    record_execution,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_observed(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        receipt = await record_execution(session, evidence)
        assert receipt.stored is True
        assert receipt.idempotent is False
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    assert stored is not None
    assert stored.evidence.execution_id == evidence.execution_id
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    # No operator approval yet -> require_operator_review keeps it NOT_READY.
    assert stored.evidence_status is Status.NOT_READY


async def test_daily_and_rule_rows_persisted(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        daily = (
            await session.execute(
                select(KisCandidateCanaryExecutionDayRecord).where(
                    KisCandidateCanaryExecutionDayRecord.execution_id
                    == evidence.execution_id
                )
            )
        ).scalars().all()
        rules = (
            await session.execute(
                select(KisCandidateCanaryExecutionRollbackRuleRecord).where(
                    KisCandidateCanaryExecutionRollbackRuleRecord.execution_id
                    == evidence.execution_id
                )
            )
        ).scalars().all()
    assert len(daily) == evidence.observation_day_count
    assert len(rules) == len(evidence.aggregate_rollback_rule_summary)


async def test_denormalized_columns_match_evidence(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        row = (
            await session.execute(
                select(KisCandidateCanaryExecutionRecord).where(
                    KisCandidateCanaryExecutionRecord.execution_id
                    == evidence.execution_id
                )
            )
        ).scalar_one()
    assert row.status == evidence.status.value
    assert row.breach_day_count == evidence.breach_day_count
    assert row.observation_day_count == evidence.observation_day_count
    assert row.submitted is False
    assert row.network_calls == 0


async def test_replay_parity_round_trip(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    assert stored is not None
    assert stored.evidence.aggregate_rollback_rule_summary == (
        evidence.aggregate_rollback_rule_summary
    )


async def test_replay_mismatch_on_tampered_column(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        row = (
            await session.execute(
                select(KisCandidateCanaryExecutionRecord).where(
                    KisCandidateCanaryExecutionRecord.execution_id
                    == evidence.execution_id
                )
            )
        ).scalar_one()
        row.breach_day_count = row.breach_day_count + 5
        await session.flush()
        with pytest.raises(
            CandidateCanaryExecutionRepositoryError, match="REPLAY_MISMATCH"
        ):
            await CandidateCanaryExecutionRepository(session).get_execution(
                evidence.execution_id
            )


async def test_idempotent_same_fingerprint(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        receipt1 = await record_execution(session, evidence)
        receipt2 = await record_execution(session, evidence)
    assert receipt1.stored is True
    assert receipt2.stored is False
    assert receipt2.idempotent is True


async def test_conflict_on_divergent_stored_fingerprint(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        row = (
            await session.execute(
                select(KisCandidateCanaryExecutionRecord).where(
                    KisCandidateCanaryExecutionRecord.execution_id
                    == evidence.execution_id
                )
            )
        ).scalar_one()
        # Tamper the stored fingerprint so a re-record collides on execution_id
        # while the fingerprint diverges -> fail closed before replay.
        row.output_fingerprint = "d" * 64
        await session.flush()
        with pytest.raises(
            CandidateCanaryExecutionRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            await CandidateCanaryExecutionRepository(session).record_evidence(
                evidence, now=P8S_NOW
            )


async def test_review_record_and_list(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        repository = CandidateCanaryExecutionRepository(session)
        review = await repository.record_review(
            evidence.execution_id,
            operator_name="alice",
            decision="APPROVED",
            reason="canary acceptable",
            now=P8S_NOW,
        )
        reviews = await repository.list_reviews(evidence.execution_id)
    assert review.decision is Decision.APPROVED
    assert len(reviews) == 1
    assert reviews[0].review_id == review.review_id


async def test_review_idempotent(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        repository = CandidateCanaryExecutionRepository(session)
        review1 = await repository.record_review(
            evidence.execution_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=P8S_NOW,
        )
        review2 = await repository.record_review(
            evidence.execution_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=P8S_NOW,
        )
    assert review1.review_id == review2.review_id


async def test_approve_breached_rejected(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = breached_evidence()
        await record_execution(session, evidence)
        repository = CandidateCanaryExecutionRepository(session)
        with pytest.raises(
            CandidateCanaryExecutionRepositoryError,
            match="SOURCE_NOT_REVIEW_CANDIDATE",
        ):
            await repository.record_review(
                evidence.execution_id,
                operator_name="alice",
                decision="APPROVED",
                reason="should fail",
                now=P8S_NOW,
            )


async def test_review_execution_not_found(p8s_database):
    async with p8s_database["factory"]() as session:
        repository = CandidateCanaryExecutionRepository(session)
        with pytest.raises(
            CandidateCanaryExecutionRepositoryError, match="EXECUTION_NOT_FOUND"
        ):
            await repository.record_review(
                "CSCE-" + "0" * 24,
                operator_name="alice",
                decision="APPROVED",
                reason="should fail",
                now=P8S_NOW,
            )


async def test_get_not_found(p8s_database):
    async with p8s_database["factory"]() as session:
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            "CSCE-" + "0" * 24
        )
    assert stored is None


async def test_list_executions_for_date(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        results = await CandidateCanaryExecutionRepository(
            session
        ).list_executions_for_date(evidence.end_date)
    assert len(results) == 1
    assert results[0].evidence.execution_id == evidence.execution_id


async def test_legacy_only_is_review_only(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = legacy_only_evidence()
        await record_execution(session, evidence)
        stored = await CandidateCanaryExecutionRepository(session).get_execution(
            evidence.execution_id
        )
    assert stored is not None
    assert stored.evidence_status is Status.REVIEW_ONLY


async def test_approval_promotes_to_review_candidate(p8s_database):
    async with p8s_database["factory"]() as session:
        evidence = observed_evidence()
        await record_execution(session, evidence)
        repository = CandidateCanaryExecutionRepository(session)
        await repository.record_review(
            evidence.execution_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=P8S_NOW,
        )
        stored = await repository.get_execution(evidence.execution_id)
    assert stored is not None
    assert stored.evidence_status is Status.CANARY_REVIEW_CANDIDATE
