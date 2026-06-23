from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.data.factor_models import (
    FACTOR_REASON_DESCRIPTIONS,
    CandidateFactorEvidence,
    FactorName,
    FactorReasonCode,
    MarketRegime,
    MarketRegimeSnapshot,
)


KST = ZoneInfo("Asia/Seoul")


def test_reason_codes_have_stable_human_descriptions():
    assert set(FACTOR_REASON_DESCRIPTIONS) == set(FactorReasonCode)
    assert FACTOR_REASON_DESCRIPTIONS[FactorReasonCode.MARKET_REGIME_RISK_OFF]


def test_market_regime_requires_timezone_aware_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        MarketRegimeSnapshot(
            as_of_date=date(2026, 6, 22),
            created_at=datetime(2026, 6, 22, 16, 0, 0),
            regime=MarketRegime.NEUTRAL,
            regime_score=Decimal("0"),
            reason_codes=[FactorReasonCode.MARKET_REGIME_NEUTRAL],
        )


def test_qwen_candidate_factor_evidence_requires_all_factor_scores():
    with pytest.raises(ValueError, match="missing factors"):
        CandidateFactorEvidence(
            symbol="005930",
            rank=1,
            composite_score=Decimal("0.5"),
            factor_scores={FactorName.VALUE: Decimal("0.5")},
            reason_codes=[FactorReasonCode.VALUE_NEUTRAL],
            universe_snapshot_id="UNI-1",
            factor_snapshot_id="FAC-1",
            market_regime=MarketRegime.NEUTRAL,
        )

    candidate = CandidateFactorEvidence(
        symbol="005930",
        rank=1,
        composite_score=Decimal("0.5"),
        factor_scores={factor: Decimal("0.5") for factor in FactorName},
        reason_codes=[
            FactorReasonCode.MOMENTUM_POSITIVE,
            FactorReasonCode.MOMENTUM_POSITIVE,
            FactorReasonCode.VALUE_NEUTRAL,
        ],
        universe_snapshot_id="UNI-1",
        factor_snapshot_id="FAC-1",
        market_regime=MarketRegime.NEUTRAL,
    )
    assert candidate.reason_codes == [
        FactorReasonCode.MOMENTUM_POSITIVE,
        FactorReasonCode.VALUE_NEUTRAL,
    ]
    assert datetime(2026, 6, 22, 16, tzinfo=KST).tzinfo is not None
