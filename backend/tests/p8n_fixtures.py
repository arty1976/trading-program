from __future__ import annotations

from decimal import Decimal

from backend.data.factor_models import (
    CandidateFactorEvidence,
    FactorName,
    FactorReasonCode,
    MarketRegime,
)
from backend.tests.p8m_fixtures import P8M_AS_OF, P8M_NOW, hook_config, make_active_adoption


def p5c_candidates(count: int = 8) -> list[CandidateFactorEvidence]:
    """P5C candidates with tied legacy composites but divergent factor profiles."""
    candidates: list[CandidateFactorEvidence] = []
    denominator = Decimal(max(count - 1, 1))
    for index in range(count):
        rising = Decimal(index) / denominator
        falling = Decimal("1") - rising
        factor_scores = {
            FactorName.VALUE: rising,
            FactorName.QUALITY: rising,
            FactorName.TRADING_VALUE_FLOW: rising,
            FactorName.MOMENTUM: falling,
            FactorName.LOW_VOLATILITY: falling,
            FactorName.LIQUIDITY: falling,
        }
        composite = Decimal("0.5")
        candidates.append(
            CandidateFactorEvidence(
                symbol=f"{100000 + index:06d}",
                rank=index + 1,
                composite_score=composite,
                factor_scores=factor_scores,
                reason_codes=[FactorReasonCode.VALUE_NEUTRAL],
                evidence={"candidate_contract": "p5c.v1"},
                universe_snapshot_id="UNI-P8N",
                factor_snapshot_id="FAC-P8N",
                market_regime=MarketRegime.NEUTRAL,
            )
        )
    return candidates


def sector_map(count: int = 8) -> dict[str, str]:
    return {
        f"{100000 + index:06d}": ("TECH" if index % 2 == 0 else "FINANCE")
        for index in range(count)
    }


def candidate_document(count: int = 8) -> dict:
    return {
        "candidates": [item.model_dump(mode="json") for item in p5c_candidates(count)],
        "sector_by_symbol": sector_map(count),
    }


__all__ = [
    "P8M_AS_OF",
    "P8M_NOW",
    "candidate_document",
    "hook_config",
    "make_active_adoption",
    "p5c_candidates",
    "sector_map",
]
