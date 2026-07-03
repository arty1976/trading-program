from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    CandidateShadowReviewDecision,
    shadow_validation_columns,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
    CandidateShadowRepositoryError,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)
from backend.tests.p8o_fixtures import (
    P8O_NOW,
    legacy_used_evidence,
    record_shadow_evidence,
    shadow_validated_evidence,
)


@pytest.mark.asyncio
async def test_record_and_get_shadow_validated(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        receipt = await record_shadow_evidence(session, evidence)
        assert receipt.stored is True
        assert receipt.idempotent is False
        stored = await CandidateShadowRepository(session).get_evidence(
            evidence.validation_id
        )
    assert stored is not None
    assert stored.evidence.validation_id == evidence.validation_id
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert stored.evidence.status is FactorEngineValidationStatus.SHADOW_VALIDATED


@pytest.mark.asyncio
async def test_record_legacy_used(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await legacy_used_evidence()
        receipt = await record_shadow_evidence(session, evidence)
        assert receipt.stored is True
        stored = await CandidateShadowRepository(session).get_evidence(
            evidence.validation_id
        )
    assert stored is not None
    assert stored.evidence.status is FactorEngineValidationStatus.LEGACY_USED
    assert stored.evidence_status is CandidateShadowPersistenceStatus.REVIEW_ONLY


@pytest.mark.asyncio
async def test_idempotent_same_fingerprint(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        receipt1 = await record_shadow_evidence(session, evidence)
        receipt2 = await record_shadow_evidence(session, evidence)
    assert receipt1.stored is True
    assert receipt2.stored is False
    assert receipt2.idempotent is True


@pytest.mark.asyncio
async def test_conflict_different_fingerprint(p8o_database):
    from backend.portfolio.factor_candidate_shadow_models import (
        FactorCandidateShadowEvidence,
        factor_candidate_shadow_fingerprint,
    )

    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        payload = evidence.model_dump(mode="python")
        payload["next_step_recommendation"] = "P8O_CONFLICT_TEST"
        payload.pop("output_fingerprint")
        payload.pop("generated_at")
        new_fp = factor_candidate_shadow_fingerprint(payload)
        altered = FactorCandidateShadowEvidence(
            **payload,
            output_fingerprint=new_fp,
            generated_at=evidence.generated_at,
        )
        with pytest.raises(
            CandidateShadowRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            repository = CandidateShadowRepository(session)
            await repository.record_evidence(altered, now=P8O_NOW)


@pytest.mark.asyncio
async def test_row_replay_parity(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        stored = await CandidateShadowRepository(session).get_evidence(
            evidence.validation_id
        )
    assert stored is not None
    assert len(stored.evidence.symbol_metrics) == evidence.candidate_count


@pytest.mark.asyncio
async def test_sector_shift_replay_parity(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        stored = await CandidateShadowRepository(session).get_evidence(
            evidence.validation_id
        )
    assert stored is not None
    if evidence.sector_distribution_shift:
        assert stored.evidence.sector_distribution_shift == evidence.sector_distribution_shift


@pytest.mark.asyncio
async def test_review_record_and_list(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        review = await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="rollout acceptable",
            now=P8O_NOW,
        )
        reviews = await repository.list_reviews(evidence.validation_id)
    assert review.decision is CandidateShadowReviewDecision.APPROVED
    assert len(reviews) == 1
    assert reviews[0].review_id == review.review_id


@pytest.mark.asyncio
async def test_review_idempotent(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        review1 = await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="rollout acceptable",
            now=P8O_NOW,
        )
        review2 = await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="rollout acceptable",
            now=P8O_NOW,
        )
    assert review1.review_id == review2.review_id


@pytest.mark.asyncio
async def test_approve_non_shadow_validated_blocked(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await legacy_used_evidence()
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        with pytest.raises(
            CandidateShadowRepositoryError, match="NOT_APPROVAL_CANDIDATE"
        ):
            await repository.record_review(
                evidence.validation_id,
                operator_name="alice",
                decision="APPROVED",
                reason="should fail",
                now=P8O_NOW,
            )


@pytest.mark.asyncio
async def test_review_not_found(p8o_database):
    async with p8o_database["factory"]() as session:
        repository = CandidateShadowRepository(session)
        with pytest.raises(
            CandidateShadowRepositoryError, match="NOT_FOUND"
        ):
            await repository.record_review(
                "nonexistent-id",
                operator_name="alice",
                decision="APPROVED",
                reason="should fail",
                now=P8O_NOW,
            )


@pytest.mark.asyncio
async def test_get_not_found(p8o_database):
    async with p8o_database["factory"]() as session:
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence("nonexistent")
    assert stored is None
