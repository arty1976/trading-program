from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import update

from backend.backtest.factor_adoption_repository import FactorAdoptionRepository
from backend.data.factor_models import FactorName
from backend.db.models.kis_factor_scoring import KisFactorScoringAdoptionRecord
from backend.portfolio.factor_candidate_shadow_models import MinCrossSectionStatus
from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.portfolio.factor_engine_validation_models import FactorEngineValidationStatus
from backend.tests.p8n_fixtures import (
    P8M_NOW,
    hook_config,
    make_active_adoption,
    p5c_candidates,
    sector_map,
)


@pytest.mark.asyncio
async def test_flag_off_preserves_p5c_legacy_candidates():
    candidates = p5c_candidates()
    result = await run_p5c_candidate_shadow_validation(
        hook_config(), candidates, now=P8M_NOW, sector_by_symbol=sector_map()
    )
    assert result.candidates == candidates
    assert result.evidence.status is FactorEngineValidationStatus.LEGACY_USED
    assert result.evidence.adopted_output_fingerprint is None
    assert all(item.adopted_score is None for item in result.evidence.symbol_metrics)


@pytest.mark.asyncio
async def test_flag_on_runs_adopted_scoring_in_shadow_only(p8m_database):
    candidates = p5c_candidates()
    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        result = await run_p5c_candidate_shadow_validation(
            hook_config(
                apply_active_adoption=True,
                expected_adoption_id=adoption.adoption_id,
                expected_policy_fingerprint=adoption.policy_fingerprint,
            ),
            candidates,
            session=session,
            now=P8M_NOW,
            sector_by_symbol=sector_map(),
            top_n=3,
        )
    evidence = result.evidence
    assert result.candidates == candidates
    assert evidence.status is FactorEngineValidationStatus.SHADOW_VALIDATED
    assert evidence.adoption_id == adoption.adoption_id
    assert evidence.changed_symbol_count > 0
    assert 0 <= evidence.top_n_overlap <= 3
    assert evidence.sector_distribution_shift is not None
    assert evidence.min_cross_section_status is MinCrossSectionStatus.PASS
    assert all(item.adopted_score is not None for item in evidence.symbol_metrics)


@pytest.mark.asyncio
async def test_no_active_and_revoked_adoption_are_not_ready(p8m_database):
    async with p8m_database["factory"]() as session:
        no_active = await run_p5c_candidate_shadow_validation(
            hook_config(apply_active_adoption=True),
            p5c_candidates(),
            session=session,
            now=P8M_NOW,
        )
        adoption = await make_active_adoption(session)
        await FactorAdoptionRepository(session).record_revocation(
            adoption.adoption_id,
            operator_name="alice",
            reason="revoke for test",
            now=P8M_NOW,
        )
        revoked = await run_p5c_candidate_shadow_validation(
            hook_config(apply_active_adoption=True),
            p5c_candidates(),
            session=session,
            now=P8M_NOW,
        )
    assert no_active.evidence.status is FactorEngineValidationStatus.NOT_READY
    assert revoked.evidence.status is FactorEngineValidationStatus.NOT_READY


@pytest.mark.asyncio
async def test_multiple_active_policies_return_fail(p8m_database):
    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        session.add(
            KisFactorScoringAdoptionRecord(
                adoption_id="FSA-" + "9" * 24,
                comparison_id=adoption.comparison_id,
                policy_version=adoption.policy_version,
                policy_fingerprint=adoption.policy_fingerprint,
                policy_json=adoption.policy.model_dump(mode="json"),
                operator_name="corruptor",
                reason="illegal second active row",
                adopted_at=P8M_NOW,
                created_at=P8M_NOW,
            )
        )
        await session.flush()
        result = await run_p5c_candidate_shadow_validation(
            hook_config(apply_active_adoption=True),
            p5c_candidates(),
            session=session,
            now=P8M_NOW,
        )
    assert result.evidence.status is FactorEngineValidationStatus.FAIL
    assert "P8N_MULTIPLE_ACTIVE_ADOPTIONS" in result.evidence.reason_codes


@pytest.mark.asyncio
async def test_policy_fingerprint_mismatch_returns_fail(p8m_database):
    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        await session.execute(
            update(KisFactorScoringAdoptionRecord)
            .where(KisFactorScoringAdoptionRecord.adoption_id == adoption.adoption_id)
            .values(policy_fingerprint="f" * 64)
        )
        result = await run_p5c_candidate_shadow_validation(
            hook_config(apply_active_adoption=True),
            p5c_candidates(),
            session=session,
            now=P8M_NOW,
        )
    assert result.evidence.status is FactorEngineValidationStatus.FAIL


@pytest.mark.asyncio
async def test_missing_factor_is_ignored_for_legacy_but_fails_when_policy_required(
    p8m_database,
):
    candidates = p5c_candidates()
    factor_scores = dict(candidates[0].factor_scores)
    factor_scores.pop(FactorName.QUALITY)
    candidates[0] = candidates[0].model_copy(update={"factor_scores": factor_scores})
    legacy = await run_p5c_candidate_shadow_validation(
        hook_config(), candidates, now=P8M_NOW
    )
    assert legacy.evidence.status is FactorEngineValidationStatus.LEGACY_USED
    assert legacy.evidence.missing_factor_count == 1

    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        required = await run_p5c_candidate_shadow_validation(
            hook_config(
                apply_active_adoption=True,
                expected_policy_fingerprint=adoption.policy_fingerprint,
            ),
            candidates,
            session=session,
            now=P8M_NOW,
        )
    assert required.evidence.status is FactorEngineValidationStatus.FAIL
    assert "P8N_FACTOR_FIELD_MISSING" in required.evidence.reason_codes


@pytest.mark.asyncio
async def test_min_cross_section_and_score_range_fail_closed():
    too_small = await run_p5c_candidate_shadow_validation(
        hook_config(min_cross_section=9), p5c_candidates(), now=P8M_NOW
    )
    assert too_small.evidence.status is FactorEngineValidationStatus.FAIL
    assert too_small.evidence.min_cross_section_status is MinCrossSectionStatus.FAIL

    candidates = p5c_candidates()
    candidates[0] = candidates[0].model_copy(
        update={"composite_score": Decimal("1.01")}
    )
    out_of_range = await run_p5c_candidate_shadow_validation(
        hook_config(), candidates, now=P8M_NOW
    )
    assert out_of_range.evidence.status is FactorEngineValidationStatus.FAIL
    assert "P8N_SCORE_OUT_OF_RANGE" in out_of_range.evidence.reason_codes


@pytest.mark.asyncio
async def test_deterministic_rank_order_is_score_desc_then_symbol():
    result = await run_p5c_candidate_shadow_validation(
        hook_config(), list(reversed(p5c_candidates())), now=P8M_NOW
    )
    same = await run_p5c_candidate_shadow_validation(
        hook_config(), p5c_candidates(), now=P8M_NOW
    )
    ranks = {
        item.symbol: item.legacy_rank for item in result.evidence.symbol_metrics
    }
    assert ranks == {
        symbol: index + 1 for index, symbol in enumerate(sorted(ranks))
    }
    assert result.evidence.output_fingerprint == same.evidence.output_fingerprint
