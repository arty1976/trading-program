from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    CandidateShadowReviewDecision,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.portfolio.factor_candidate_shadow_review import (
    submit_candidate_shadow_review,
    summarize_candidate_shadow,
)
from backend.tests.p8o_fixtures import (
    P8O_NOW,
    legacy_used_evidence,
    record_shadow_evidence,
    shadow_validated_evidence,
)


@pytest.mark.asyncio
async def test_submit_review_approved(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        review = await submit_candidate_shadow_review(
            session,
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="acceptable rollout drift",
            now=P8O_NOW,
        )
    assert review.decision is CandidateShadowReviewDecision.APPROVED


@pytest.mark.asyncio
async def test_submit_review_rejected(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        review = await submit_candidate_shadow_review(
            session,
            evidence.validation_id,
            operator_name="bob",
            decision="REJECTED",
            reason="too much drift",
            now=P8O_NOW,
        )
    assert review.decision is CandidateShadowReviewDecision.REJECTED


@pytest.mark.asyncio
async def test_summarize_approved(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="ok",
            now=P8O_NOW,
        )
        stored = await repository.get_evidence(evidence.validation_id)
    summary = summarize_candidate_shadow(stored)
    assert summary["approved"] is True
    assert summary["evidence_status"] in (
        "ROLLOUT_REVIEW_CANDIDATE",
        "ROLLOUT_BLOCKED",
        "NOT_READY",
    )


@pytest.mark.asyncio
async def test_summarize_legacy_used(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await legacy_used_evidence()
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence(evidence.validation_id)
    summary = summarize_candidate_shadow(stored)
    assert summary["evidence_status"] == "REVIEW_ONLY"


@pytest.mark.asyncio
async def test_summarize_no_review_is_not_ready(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        stored = await repository.get_evidence(evidence.validation_id)
    summary = summarize_candidate_shadow(stored)
    assert summary["evidence_status"] in ("NOT_READY", "ROLLOUT_BLOCKED")
    assert summary["approved"] is False
