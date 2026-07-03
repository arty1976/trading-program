from __future__ import annotations

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from backend.db.models.kis_candidate_shadow import (
    KisCandidateShadowRowRecord,
    KisCandidateShadowSectorShiftRecord,
    KisCandidateShadowValidationRecord,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
    CandidateShadowRepositoryError,
)
from backend.tests.p8o_fixtures import (
    P8O_NOW,
    legacy_evidence,
    permissive_policy,
    shadow_evidence,
)


@pytest.mark.asyncio
async def test_store_replay_and_idempotent_re_record(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        first = await repository.record_validation(evidence, now=P8O_NOW)
        second = await repository.record_validation(evidence, now=P8O_NOW)
        stored = await repository.get_validation(
            evidence.validation_id, rollout_policy=permissive_policy()
        )
        assert first.stored is True
        assert second.idempotent is True
        assert stored.evidence == evidence
        assert len(stored.rows) == evidence.candidate_count
        assert stored.rollout_status is CandidateShadowRolloutStatus.NOT_READY


@pytest.mark.asyncio
async def test_legacy_evidence_is_stored_as_review_only(p8o_database):
    evidence = await legacy_evidence()
    async with p8o_database["factory"]() as session:
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        stored = await repository.get_validation(evidence.validation_id)
    assert stored.rollout_status is CandidateShadowRolloutStatus.REVIEW_ONLY


@pytest.mark.asyncio
async def test_same_id_different_fingerprint_conflicts(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        await session.execute(
            update(KisCandidateShadowValidationRecord)
            .where(
                KisCandidateShadowValidationRecord.shadow_validation_id
                == evidence.validation_id
            )
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(
            CandidateShadowRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            await repository.record_validation(evidence, now=P8O_NOW)


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["row", "sector", "top_n", "rank_delta"])
async def test_replay_detects_child_and_summary_tampering(p8o_database, target):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        if target == "row":
            await session.execute(
                update(KisCandidateShadowRowRecord)
                .where(
                    KisCandidateShadowRowRecord.shadow_validation_id
                    == evidence.validation_id
                )
                .values(score_delta="0.999")
            )
        elif target == "sector":
            await session.execute(
                update(KisCandidateShadowSectorShiftRecord)
                .where(
                    KisCandidateShadowSectorShiftRecord.shadow_validation_id
                    == evidence.validation_id
                )
                .values(count_delta=99)
            )
        elif target == "top_n":
            await session.execute(
                update(KisCandidateShadowValidationRecord)
                .where(
                    KisCandidateShadowValidationRecord.shadow_validation_id
                    == evidence.validation_id
                )
                .values(top_n_overlap_count=99)
            )
        else:
            await session.execute(
                update(KisCandidateShadowRowRecord)
                .where(
                    KisCandidateShadowRowRecord.shadow_validation_id
                    == evidence.validation_id
                )
                .values(rank_delta=99)
            )
        with pytest.raises(
            CandidateShadowRepositoryError, match="P8O_SHADOW_VALIDATION_REPLAY_MISMATCH"
        ):
            await repository.get_validation(evidence.validation_id)


@pytest.mark.asyncio
async def test_database_rejects_true_submit_flag(p8o_database):
    evidence = await legacy_evidence()
    async with p8o_database["factory"]() as session:
        repository = CandidateShadowRepository(session)
        await repository.record_validation(evidence, now=P8O_NOW)
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisCandidateShadowValidationRecord)
                .where(
                    KisCandidateShadowValidationRecord.shadow_validation_id
                    == evidence.validation_id
                )
                .values(submitted=True)
            )
