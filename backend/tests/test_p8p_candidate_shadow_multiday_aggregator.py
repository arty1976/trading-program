from __future__ import annotations

from decimal import Decimal

import pytest

from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    aggregate_candidate_shadow_multiday,
    build_candidate_shadow_multiday_evidence,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayStatus,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
    CandidateShadowRepositoryError,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import (
    clone_shadow_evidence,
    permissive_multiday_config,
    stored_window,
)


@pytest.mark.asyncio
async def test_candidate_window_is_staged_rollout_candidate(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    config = permissive_multiday_config(base, count=3)
    evidence = build_candidate_shadow_multiday_evidence(
        stored_window(base, 3), config, now=P8O_NOW
    )
    assert evidence.status is CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE
    assert evidence.rollout_candidate_ratio == 1
    assert evidence.mean_score_delta >= 0
    assert evidence.worst_score_delta >= evidence.mean_score_delta
    assert evidence.network_calls == 0
    assert not evidence.candidate_ranking_apply_allowed


@pytest.mark.asyncio
async def test_empty_short_and_review_only_windows(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    empty = build_candidate_shadow_multiday_evidence(
        [], permissive_multiday_config(base, count=1), now=P8O_NOW
    )
    short_config = permissive_multiday_config(base, count=2, min_validation_days=3)
    short = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2), short_config, now=P8O_NOW
    )
    review = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2, rollout_status=CandidateShadowRolloutStatus.REVIEW_ONLY),
        permissive_multiday_config(base, count=2),
        now=P8O_NOW,
    )
    assert empty.status is CandidateShadowMultidayStatus.NOT_READY
    assert short.status is CandidateShadowMultidayStatus.FAIL
    assert review.status is CandidateShadowMultidayStatus.REVIEW_ONLY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"min_rollout_candidate_ratio": "1"}, "P8P_ROLLOUT_CANDIDATE_RATIO_BELOW_MINIMUM"),
        ({"min_mean_top_n_overlap_ratio": "1"}, "P8P_MEAN_TOP_N_OVERLAP_BELOW_MINIMUM"),
        ({"min_worst_top_n_overlap_ratio": "1"}, "P8P_WORST_TOP_N_OVERLAP_BELOW_MINIMUM"),
        ({"max_mean_rank_delta": "0"}, "P8P_MEAN_RANK_DELTA_ABOVE_MAXIMUM"),
        ({"max_worst_rank_delta": "0"}, "P8P_WORST_RANK_DELTA_ABOVE_MAXIMUM"),
        ({"max_mean_top_n_drift_ratio": "0"}, "P8P_MEAN_TOP_N_DRIFT_ABOVE_MAXIMUM"),
        ({"max_worst_top_n_drift_ratio": "0"}, "P8P_WORST_TOP_N_DRIFT_ABOVE_MAXIMUM"),
        ({"max_sector_shift_days_ratio": "0"}, "P8P_SECTOR_SHIFT_DAYS_ABOVE_MAXIMUM"),
        ({"max_churn_ratio": "0"}, "P8P_CHURN_RATIO_ABOVE_MAXIMUM"),
        (
            {"max_worst_rank_delta": "0", "max_outlier_day_ratio": "0"},
            "P8P_OUTLIER_DAY_RATIO_ABOVE_MAXIMUM",
        ),
    ],
)
async def test_thresholds_block_staged_rollout(p8o_database, overrides, reason):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    rows = stored_window(base, 2)
    if "min_rollout_candidate_ratio" in overrides:
        rows[0] = rows[0].model_copy(
            update={"rollout_status": CandidateShadowRolloutStatus.ROLLOUT_BLOCKED}
        )
    config = permissive_multiday_config(base, count=2, **overrides)
    evidence = build_candidate_shadow_multiday_evidence(rows, config, now=P8O_NOW)
    assert evidence.status is CandidateShadowMultidayStatus.STAGED_ROLLOUT_BLOCKED
    assert reason in evidence.reason_codes


@pytest.mark.asyncio
async def test_policy_guards_and_replay_failure_fail_closed(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    mismatch = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2),
        permissive_multiday_config(base, count=2, expected_policy_fingerprint="0" * 64),
        now=P8O_NOW,
    )
    multiple = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2, policy_fingerprints=["1" * 64, "2" * 64]),
        permissive_multiday_config(base, count=2),
        now=P8O_NOW,
    )
    adoption_mismatch = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2),
        permissive_multiday_config(
            base,
            count=2,
            expected_adoption_id="FSA-" + "0" * 24,
        ),
        now=P8O_NOW,
    )
    multiple_adoptions = build_candidate_shadow_multiday_evidence(
        stored_window(
            base,
            2,
            adoption_ids=["FSA-" + "1" * 24, "FSA-" + "2" * 24],
        ),
        permissive_multiday_config(base, count=2),
        now=P8O_NOW,
    )

    class BrokenRepository:
        async def list_validations(self, **_kwargs):
            raise CandidateShadowRepositoryError(
                "P8O_SHADOW_VALIDATION_REPLAY_MISMATCH"
            )

    replay = await aggregate_candidate_shadow_multiday(
        BrokenRepository(), permissive_multiday_config(base, count=2), now=P8O_NOW
    )
    assert mismatch.status is CandidateShadowMultidayStatus.FAIL
    assert "P8P_POLICY_FINGERPRINT_MISMATCH" in mismatch.reason_codes
    assert multiple.status is CandidateShadowMultidayStatus.FAIL
    assert "P8P_MULTIPLE_POLICIES_IN_WINDOW" in multiple.reason_codes
    assert "P8P_ADOPTION_ID_MISMATCH" in adoption_mismatch.reason_codes
    assert "P8P_MULTIPLE_ADOPTIONS_IN_WINDOW" in multiple_adoptions.reason_codes
    assert replay.status is CandidateShadowMultidayStatus.FAIL
    assert "P8P_P8O_REPLAY_PARITY_FAILED" in replay.reason_codes


@pytest.mark.asyncio
async def test_output_fingerprint_is_deterministic(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    config = permissive_multiday_config(base, count=2)
    rows = stored_window(base, 2)
    left = build_candidate_shadow_multiday_evidence(rows, config, now=P8O_NOW)
    right = build_candidate_shadow_multiday_evidence(
        list(reversed(rows)), config, now=P8O_NOW.replace(hour=17)
    )
    assert left.output_fingerprint == right.output_fingerprint
    assert left.aggregation_id == right.aggregation_id


@pytest.mark.asyncio
async def test_aggregation_reads_p8o_rows_through_typed_repository(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
        repository = CandidateShadowRepository(session)
        await repository.record_validation(
            clone_shadow_evidence(base, index=0), now=P8O_NOW
        )
        await repository.record_validation(
            clone_shadow_evidence(base, index=1), now=P8O_NOW
        )
        await session.commit()
        evidence = await aggregate_candidate_shadow_multiday(
            repository,
            permissive_multiday_config(base, count=2),
            now=P8O_NOW,
        )
    assert evidence.validation_day_count == 2
    assert [item.as_of_date for item in evidence.daily_rollups] == sorted(
        item.as_of_date for item in evidence.daily_rollups
    )
