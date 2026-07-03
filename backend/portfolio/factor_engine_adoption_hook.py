"""P8M gated hook: legacy-proxy vs adopted factor scoring at the composite stage.

The legacy path is a legacy-compatible proxy of the P5C composite stage: each
raw factor value is FIXED_CLAMP-normalised then combined with an arithmetic
mean — no percentile remap — matching P5C's ``_average`` semantics and its
``composite_score in [0,1]`` contract. The adopted path reuses the P8K
scoring pipeline (winsorize → normalise → sector-neutralise → weighted sum →
percentile remap) with the policy resolved from the P8L active adoption.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from backend.backtest.factor_adoption_models import (
    ActiveAdoptionResolution,
    FactorScoringAdoption,
)
from backend.backtest.factor_adoption_repository import FactorAdoptionRepository
from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    _normalize,
    _percentile_remap,
    _sector_neutralize,
    _winsorize,
    factor_scoring_policy_fingerprint,
)
from backend.portfolio.factor_engine_validation_models import (
    P8M_FACTOR_FIELDS,
    FactorEngineHookConfig,
    FactorInputRow,
)


SCORE_QUANT = Decimal("0.000001")
LEGACY_CLAMP_SCALE = Decimal("0.25")
LEGACY_CLAMP_OFFSET = Decimal("0.5")


class FactorEngineHookError(RuntimeError):
    """Raised when the adoption hook must fail closed."""


def legacy_composite_scores(rows: list[FactorInputRow]) -> dict[str, Decimal]:
    """P5C-style composite proxy: fixed clamp per factor, arithmetic mean."""
    scores: dict[str, Decimal] = {}
    for row in rows:
        clamped = [
            _clamp01(value * LEGACY_CLAMP_SCALE + LEGACY_CLAMP_OFFSET)
            for value in row.factor_values().values()
            if value is not None
        ]
        if len(clamped) != len(P8M_FACTOR_FIELDS):
            raise FactorEngineHookError("P8M_FACTOR_FIELD_MISSING")
        scores[row.symbol] = (
            sum(clamped, Decimal("0")) / Decimal(len(clamped))
        ).quantize(SCORE_QUANT)
    return scores


def adopted_composite_scores(
    policy: FactorScoringPolicy, rows: list[FactorInputRow]
) -> dict[str, Decimal]:
    """Apply the adopted P8K policy to one cross-section of raw factor rows."""
    factors = list(policy.factor_weights)
    for row in rows:
        values = row.factor_values()
        if any(values.get(name) is None for name in factors):
            raise FactorEngineHookError("P8M_FACTOR_FIELD_MISSING")
    if len(rows) < policy.min_cross_section:
        raise FactorEngineHookError("P8M_MIN_CROSS_SECTION")

    sectors = {row.symbol: row.sector or "UNCLASSIFIED" for row in rows}
    normalized_by_factor: dict[str, dict[str, Decimal]] = {}
    for name in factors:
        raw = {row.symbol: Decimal(row.factor_values()[name]) for row in rows}
        if policy.winsorize_enabled:
            raw = _winsorize(raw, policy.winsorize_lower_pct, policy.winsorize_upper_pct)
        normalized = _normalize(policy, raw)
        if policy.sector_neutralize:
            normalized = _sector_neutralize(policy, normalized, sectors)
        normalized_by_factor[name] = normalized

    composite = {
        row.symbol: sum(
            (
                policy.factor_weights[name] * normalized_by_factor[name][row.symbol]
                for name in factors
            ),
            Decimal("0"),
        )
        for row in rows
    }
    return {
        symbol: score.quantize(SCORE_QUANT)
        for symbol, score in _percentile_remap(composite).items()
    }


async def resolve_adopted_policy(
    session: AsyncSession,
    config: FactorEngineHookConfig,
    *,
    now: datetime,
) -> tuple[ActiveAdoptionResolution, FactorScoringAdoption | None]:
    """Resolve the P8L active adoption read-only and enforce explicit expectations."""
    repository = FactorAdoptionRepository(session)
    resolution = await repository.resolve_active_adoption(now=now)
    if not resolution.resolved:
        if config.expected_adoption_id or config.expected_policy_fingerprint:
            raise FactorEngineHookError("P8M_EXPECTED_ADOPTION_NOT_ACTIVE")
        return resolution, None
    if (
        config.expected_adoption_id
        and config.expected_adoption_id != resolution.adoption_id
    ):
        raise FactorEngineHookError("P8M_EXPECTED_ADOPTION_MISMATCH")
    if (
        config.expected_policy_fingerprint
        and config.expected_policy_fingerprint != resolution.policy_fingerprint
    ):
        raise FactorEngineHookError("P8M_EXPECTED_POLICY_FINGERPRINT_MISMATCH")
    adoptions = await repository.list_adoptions(resolution.comparison_id)
    adoption = next(
        (item for item in adoptions if item.adoption_id == resolution.adoption_id),
        None,
    )
    if adoption is None:
        raise FactorEngineHookError("P8M_ADOPTION_REPLAY_MISMATCH")
    if factor_scoring_policy_fingerprint(adoption.policy) != resolution.policy_fingerprint:
        raise FactorEngineHookError("P8M_POLICY_FINGERPRINT_MISMATCH")
    return resolution, adoption


def _clamp01(value: Decimal) -> Decimal:
    return min(Decimal("1"), max(Decimal("0"), value))
