from __future__ import annotations

from decimal import Decimal

import pytest

from backend.backtest.factor_scoring import FactorScoringPolicy, Normalization
from backend.portfolio.factor_engine_adoption_hook import (
    FactorEngineHookError,
    adopted_composite_scores,
    legacy_composite_scores,
    resolve_adopted_policy,
)
from backend.tests.p8m_fixtures import (
    P8M_NOW,
    factor_rows,
    hook_config,
    make_active_adoption,
)


def test_legacy_proxy_is_arithmetic_mean_without_remap():
    rows = factor_rows(1, value=Decimal("0"), quality=Decimal("0"),
                       momentum=Decimal("0"), low_volatility=Decimal("0"),
                       liquidity=Decimal("0"), flow=Decimal("0"))
    # All-zero raw values clamp to the offset (0.5); the mean must stay 0.5 —
    # a percentile remap would force a lone symbol to 0.5 too, so use two rows
    # with different values to prove there is no remap.
    assert legacy_composite_scores(rows)["100000"] == Decimal("0.5")
    two = factor_rows(2)
    scores = legacy_composite_scores(two)
    assert all(Decimal("0") <= score <= Decimal("1") for score in scores.values())
    # Remap would yield exactly {0, 1}; the arithmetic-mean proxy must not.
    assert set(scores.values()) != {Decimal("0"), Decimal("1")}


def test_legacy_missing_field_fails_closed():
    rows = factor_rows(2, flow=None)
    with pytest.raises(FactorEngineHookError, match="FACTOR_FIELD_MISSING"):
        legacy_composite_scores(rows)


def _rank_policy(**updates) -> FactorScoringPolicy:
    payload = {
        "policy_version": "hook.v1",
        "normalization": Normalization.RANK,
        "min_cross_section": 3,
        "factor_weights": {"value": Decimal("1")},
    }
    payload.update(updates)
    return FactorScoringPolicy.model_validate(payload)


def test_adopted_scores_are_percentile_remapped():
    rows = factor_rows(5)
    scores = adopted_composite_scores(_rank_policy(), rows)
    assert min(scores.values()) == Decimal("0")
    assert max(scores.values()) == Decimal("1")


def test_adopted_min_cross_section_fails_closed():
    rows = factor_rows(2)
    with pytest.raises(FactorEngineHookError, match="MIN_CROSS_SECTION"):
        adopted_composite_scores(_rank_policy(min_cross_section=5), rows)


def test_adopted_missing_weighted_factor_fails_closed():
    rows = factor_rows(5, value=None)
    with pytest.raises(FactorEngineHookError, match="FACTOR_FIELD_MISSING"):
        adopted_composite_scores(_rank_policy(), rows)


@pytest.mark.asyncio
async def test_resolve_enforces_expected_adoption(p8m_database):
    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        resolution, resolved = await resolve_adopted_policy(
            session, hook_config(apply_active_adoption=True), now=P8M_NOW
        )
        assert resolution.resolved and resolved.adoption_id == adoption.adoption_id
        with pytest.raises(FactorEngineHookError, match="EXPECTED_ADOPTION_MISMATCH"):
            await resolve_adopted_policy(
                session,
                hook_config(
                    apply_active_adoption=True,
                    expected_adoption_id="FSA-" + "0" * 24,
                ),
                now=P8M_NOW,
            )
        with pytest.raises(
            FactorEngineHookError, match="EXPECTED_POLICY_FINGERPRINT_MISMATCH"
        ):
            await resolve_adopted_policy(
                session,
                hook_config(
                    apply_active_adoption=True,
                    expected_policy_fingerprint="f" * 64,
                ),
                now=P8M_NOW,
            )


@pytest.mark.asyncio
async def test_resolve_without_active_and_with_expectation(p8m_database):
    async with p8m_database["factory"]() as session:
        resolution, adoption = await resolve_adopted_policy(
            session, hook_config(apply_active_adoption=True), now=P8M_NOW
        )
        assert resolution.resolved is False and adoption is None
        with pytest.raises(FactorEngineHookError, match="EXPECTED_ADOPTION_NOT_ACTIVE"):
            await resolve_adopted_policy(
                session,
                hook_config(
                    apply_active_adoption=True,
                    expected_adoption_id="FSA-" + "0" * 24,
                ),
                now=P8M_NOW,
            )
