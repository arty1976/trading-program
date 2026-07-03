from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.backtest.factor_adoption_models import FactorScoringAdoption
from backend.backtest.factor_adoption_repository import FactorAdoptionRepository
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineHookConfig,
    FactorInputRow,
)
from backend.tests.p8k_fixtures import improved_evidence


P8M_NOW = datetime(2026, 7, 3, 14, 0, tzinfo=ZoneInfo("Asia/Seoul"))
P8M_AS_OF = date(2026, 7, 3)
_SECTORS = ("SECTOR_00", "SECTOR_01", "SECTOR_02")


def hook_config(**updates) -> FactorEngineHookConfig:
    payload = {
        "validation_id": "p8m-validation",
        "apply_active_adoption": False,
        "as_of_date": P8M_AS_OF,
        "min_cross_section": 5,
    }
    payload.update(updates)
    return FactorEngineHookConfig.model_validate(payload)


def factor_rows(count: int = 8, **overrides) -> list[FactorInputRow]:
    """Deterministic cross-section: value/quality/flow rise with the index."""
    rows: list[FactorInputRow] = []
    for index in range(count):
        payload = {
            "as_of_date": P8M_AS_OF,
            "symbol": f"{100000 + index:06d}",
            "sector": _SECTORS[index % len(_SECTORS)],
            "value": Decimal(index) - Decimal(count) / 2,
            "quality": Decimal(index) * Decimal("0.5"),
            "momentum": Decimal((-1) ** index),
            "low_volatility": Decimal("0.1") * Decimal(index % 3),
            "liquidity": Decimal("-0.2") * Decimal(index % 4),
            "flow": Decimal(index) * Decimal("0.25") - Decimal("1"),
        }
        payload.update(overrides)
        rows.append(FactorInputRow.model_validate(payload))
    return rows


async def make_active_adoption(session) -> FactorScoringAdoption:
    """Record P8K improved evidence, approve it, and adopt its policy."""
    repository = FactorAdoptionRepository(session)
    evidence = improved_evidence()
    await repository.record_comparison(evidence, now=P8M_NOW)
    await repository.record_review(
        evidence.comparison_id,
        operator_name="alice",
        decision="APPROVED",
        reason="robust improvement across seeds",
        now=P8M_NOW,
    )
    adoption = await repository.record_adoption(
        evidence.comparison_id,
        operator_name="alice",
        reason="adopt improved factor scoring policy",
        now=P8M_NOW,
    )
    await session.flush()
    return adoption
