from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from backend.backtest.factor_adoption_repository import (
    FactorAdoptionRepository,
    FactorAdoptionRepositoryError,
)
from backend.db.models.kis_factor_scoring import (
    KisFactorComparisonFactorIcRecord,
    KisFactorComparisonRecord,
    KisFactorComparisonSeedResultRecord,
)
from backend.tests.p8l_fixtures import (
    P8L_NOW,
    fail_evidence,
    improved_evidence,
    not_improved_evidence,
)


@pytest.mark.asyncio
async def test_round_trip_all_source_statuses(p8l_database):
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        for evidence in (improved_evidence(), not_improved_evidence(), fail_evidence()):
            receipt = await repository.record_comparison(evidence, now=P8L_NOW)
            assert receipt.stored is True
            stored = await repository.get_comparison(evidence.comparison_id)
            assert stored is not None
            assert stored.evidence == evidence
        await session.commit()


@pytest.mark.asyncio
async def test_re_record_is_idempotent_and_conflict_fails_closed(p8l_database):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        first = await repository.record_comparison(evidence, now=P8L_NOW)
        second = await repository.record_comparison(evidence, now=P8L_NOW)
        assert first.stored is True
        assert second.idempotent is True
        await session.execute(
            update(KisFactorComparisonRecord)
            .where(KisFactorComparisonRecord.comparison_id == evidence.comparison_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(
            FactorAdoptionRepositoryError,
            match="P8L_COMPARISON_FINGERPRINT_CONFLICT",
        ):
            await repository.record_comparison(evidence, now=P8L_NOW)


@pytest.mark.asyncio
async def test_database_rejects_true_no_submit_flag(p8l_database):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        with pytest.raises(IntegrityError):
            await session.execute(
                update(KisFactorComparisonRecord)
                .where(KisFactorComparisonRecord.comparison_id == evidence.comparison_id)
                .values(submitted=True)
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["seed", "ic", "column", "timestamp"])
async def test_replay_detects_row_column_and_timestamp_tampering(
    p8l_database, target
):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        if target == "seed":
            await session.execute(
                update(KisFactorComparisonSeedResultRecord)
                .where(
                    KisFactorComparisonSeedResultRecord.comparison_id
                    == evidence.comparison_id
                )
                .values(rank_ic_delta="999")
            )
        elif target == "ic":
            await session.execute(
                update(KisFactorComparisonFactorIcRecord)
                .where(
                    KisFactorComparisonFactorIcRecord.comparison_id
                    == evidence.comparison_id
                )
                .values(valid_days=999)
            )
        elif target == "column":
            await session.execute(
                update(KisFactorComparisonRecord)
                .where(KisFactorComparisonRecord.comparison_id == evidence.comparison_id)
                .values(seed_count=evidence.seed_count + 1)
            )
        else:
            await session.execute(
                update(KisFactorComparisonRecord)
                .where(KisFactorComparisonRecord.comparison_id == evidence.comparison_id)
                .values(generated_at=P8L_NOW + timedelta(days=1))
            )
        with pytest.raises(
            FactorAdoptionRepositoryError, match="P8L_COMPARISON_REPLAY_MISMATCH"
        ):
            await repository.get_comparison(evidence.comparison_id)
