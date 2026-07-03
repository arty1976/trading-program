from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
    CandidateShadowRepositoryError,
)
from backend.tests.p8o_fixtures import (
    P8O_NOW,
    fail_evidence,
    not_ready_evidence,
    permissive_policy,
    shadow_evidence,
)


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_review_transitions(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        stored = await repository.get_validation(
            evidence.validation_id, rollout_policy=permissive_policy()
        )
        assert stored.rollout_status is CandidateShadowRolloutStatus.NOT_READY

        await repository.record_review(
            evidence.validation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="shadow drift accepted for rollout review",
            now=P8O_NOW,
        )
        stored = await repository.get_validation(
            evidence.validation_id, rollout_policy=permissive_policy()
        )
        assert (
            stored.rollout_status
            is CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE
        )

        await repository.record_review(
            evidence.validation_id,
            operator_name="bob",
            decision="REJECTED",
            reason="rollout risk rejected",
            now=P8O_NOW,
        )
        stored = await repository.get_validation(
            evidence.validation_id, rollout_policy=permissive_policy()
        )
        assert stored.rollout_status is CandidateShadowRolloutStatus.FAIL


@pytest.mark.asyncio
async def test_review_re_request_is_idempotent(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        kwargs = {
            "operator_name": "alice",
            "decision": "APPROVED",
            "reason": "reviewed",
            "now": P8O_NOW,
        }
        first = await repository.record_review(evidence.validation_id, **kwargs)
        second = await repository.record_review(evidence.validation_id, **kwargs)
        assert first == second
        assert len(await repository.list_reviews(evidence.validation_id)) == 1


@pytest.mark.asyncio
async def test_not_ready_and_fail_sources_remain_blocked(p8o_database):
    async with p8o_database["factory"]() as session:
        repository = CandidateShadowRepository(session)
        not_ready = await not_ready_evidence(session)
        await repository.record_validation(not_ready, now=P8O_NOW)
        stored = await repository.get_validation(not_ready.validation_id)
        assert stored.rollout_status is CandidateShadowRolloutStatus.FAIL
        with pytest.raises(
            CandidateShadowRepositoryError, match="SOURCE_NOT_APPROVAL_CANDIDATE"
        ):
            await repository.record_review(
                not_ready.validation_id,
                operator_name="alice",
                decision="APPROVED",
                reason="must remain blocked",
                now=P8O_NOW,
            )

        failed = await fail_evidence()
        await repository.record_validation(failed, now=P8O_NOW)
        assert (
            await repository.get_validation(failed.validation_id)
        ).rollout_status is CandidateShadowRolloutStatus.FAIL
