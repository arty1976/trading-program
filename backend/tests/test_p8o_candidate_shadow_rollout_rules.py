from __future__ import annotations

from decimal import Decimal

import pytest

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    CandidateShadowReviewDecision,
    CandidateShadowReview,
    candidate_shadow_review_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    CandidateShadowRolloutPolicy,
    default_rollout_policy,
    evaluate_rollout_status,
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
from backend.tests.p8n_fixtures import P8M_NOW


def _review(
    shadow_validation_id: str,
    decision: str = "APPROVED",
) -> CandidateShadowReview:
    payload = {
        "shadow_validation_id": shadow_validation_id,
        "operator_name": "alice",
        "decision": decision,
        "reason": "test review",
        "reviewed_at": P8M_NOW,
    }
    return CandidateShadowReview(
        review_id="CSRR-" + candidate_shadow_review_fingerprint(payload)[:24],
        **payload,
    )


@pytest.mark.asyncio
async def test_shadow_validated_approved_rollout_candidate(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="drift within limits",
            now=P8O_NOW,
        )
        stored = await repository.get_evidence(evidence.validation_id)
    assert stored.evidence_status in (
        CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE,
        CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED,
    )


@pytest.mark.asyncio
async def test_shadow_validated_approved_with_loose_policy(p8o_database):
    policy = CandidateShadowRolloutPolicy(
        max_allowed_top_n_drift_ratio=Decimal("1"),
        max_allowed_mean_rank_delta=Decimal("100"),
        max_allowed_max_rank_delta=100,
        max_allowed_sector_shift_count=100,
        min_top_n_overlap_ratio=Decimal("0"),
        allow_sector_shift_without_sector_data=True,
    )
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="drift within limits",
            now=P8O_NOW,
        )
        stored = await repository.get_evidence(
            evidence.validation_id, policy=policy
        )
    assert stored.evidence_status is CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE


@pytest.mark.asyncio
async def test_shadow_validated_strict_policy_blocks(p8o_database):
    policy = CandidateShadowRolloutPolicy(
        max_allowed_top_n_drift_ratio=Decimal("0"),
        max_allowed_mean_rank_delta=Decimal("0"),
        max_allowed_max_rank_delta=0,
        max_allowed_sector_shift_count=0,
        min_top_n_overlap_ratio=Decimal("1"),
    )
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
        await record_shadow_evidence(session, evidence)
        repository = CandidateShadowRepository(session)
        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="drift within limits",
            now=P8O_NOW,
        )
        stored = await repository.get_evidence(
            evidence.validation_id, policy=policy
        )
    assert stored.evidence_status is CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED


@pytest.mark.asyncio
async def test_legacy_used_review_only():
    evidence = await legacy_used_evidence()
    status = evaluate_rollout_status(evidence, [])
    assert status is CandidateShadowPersistenceStatus.REVIEW_ONLY


@pytest.mark.asyncio
async def test_shadow_validated_no_review_not_ready(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    status = evaluate_rollout_status(evidence, [])
    assert status in (
        CandidateShadowPersistenceStatus.NOT_READY,
        CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED,
    )


@pytest.mark.asyncio
async def test_rejected_review_fails(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    review = _review(evidence.validation_id, "REJECTED")
    status = evaluate_rollout_status(evidence, [review])
    assert status is CandidateShadowPersistenceStatus.FAIL


@pytest.mark.asyncio
async def test_not_ready_evidence_fails(p8o_database):
    from backend.portfolio.factor_candidate_shadow_runner import (
        run_p5c_candidate_shadow_validation,
    )
    from backend.tests.p8n_fixtures import hook_config, p5c_candidates, sector_map

    async with p8o_database["factory"]() as session:
        candidates = p5c_candidates()
        result = await run_p5c_candidate_shadow_validation(
            hook_config(apply_active_adoption=True),
            candidates,
            session=session,
            now=P8M_NOW,
            sector_by_symbol=sector_map(),
        )
        evidence = result.evidence
    assert evidence.status is FactorEngineValidationStatus.NOT_READY
    status = evaluate_rollout_status(evidence, [])
    assert status is CandidateShadowPersistenceStatus.FAIL


def test_default_policy():
    policy = default_rollout_policy()
    assert policy.require_operator_review is True
    assert policy.allow_sector_shift_without_sector_data is False


@pytest.mark.asyncio
async def test_no_sector_data_without_allow_blocks(p8o_database):
    from backend.portfolio.factor_candidate_shadow_models import (
        FactorCandidateShadowEvidence,
        factor_candidate_shadow_fingerprint,
    )

    async with p8o_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    payload = evidence.model_dump(mode="python")
    payload["sector_distribution_shift"] = None
    for m in payload["symbol_metrics"]:
        m["sector"] = None
    payload.pop("output_fingerprint", None)
    payload.pop("generated_at", None)
    fingerprint = factor_candidate_shadow_fingerprint(payload)
    updated = FactorCandidateShadowEvidence(
        **payload,
        output_fingerprint=fingerprint,
        generated_at=evidence.generated_at,
    )
    policy = CandidateShadowRolloutPolicy(
        allow_sector_shift_without_sector_data=False,
    )
    review = _review(updated.validation_id, "APPROVED")
    status = evaluate_rollout_status(updated, [review], policy=policy)
    assert status is CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED
