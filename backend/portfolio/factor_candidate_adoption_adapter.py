"""Adapt P5C candidate evidence to the P8M composite adoption hook input."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from backend.data.factor_models import CandidateFactorEvidence, FactorName
from backend.portfolio.factor_candidate_shadow_models import (
    CandidateAdapterResult,
    candidate_shadow_input_fingerprint,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow


_P5C_TO_P8M = {
    "value": FactorName.VALUE,
    "quality": FactorName.QUALITY,
    "momentum": FactorName.MOMENTUM,
    "low_volatility": FactorName.LOW_VOLATILITY,
    "liquidity": FactorName.LIQUIDITY,
    "flow": FactorName.TRADING_VALUE_FLOW,
}


class FactorCandidateAdapterError(RuntimeError):
    """Raised when P5C candidate evidence cannot be mapped deterministically."""


def adapt_p5c_candidates_to_hook_rows(
    candidates: list[CandidateFactorEvidence],
    *,
    as_of_date: date,
    sector_by_symbol: dict[str, str] | None = None,
) -> CandidateAdapterResult:
    """Map P5C factor scores without changing its composite or candidate rank."""
    if not candidates:
        raise FactorCandidateAdapterError("P8N_CANDIDATES_REQUIRED")
    symbols = [candidate.symbol for candidate in candidates]
    if len(symbols) != len(set(symbols)):
        raise FactorCandidateAdapterError("P8N_DUPLICATE_SYMBOL")

    explicit_sectors = sector_by_symbol or {}
    rows: list[FactorInputRow] = []
    legacy_scores: dict[str, Decimal] = {}
    missing_by_symbol: dict[str, int] = {}
    sectors: dict[str, str | None] = {}
    for candidate in sorted(candidates, key=lambda item: item.symbol):
        factor_scores = candidate.factor_scores
        values = {
            target: factor_scores.get(source)
            for target, source in _P5C_TO_P8M.items()
        }
        missing_by_symbol[candidate.symbol] = sum(
            value is None for value in values.values()
        )
        embedded_sector = candidate.evidence.get("sector")
        sector = explicit_sectors.get(candidate.symbol)
        if sector is None and isinstance(embedded_sector, str) and embedded_sector.strip():
            sector = embedded_sector.strip()
        sectors[candidate.symbol] = sector
        rows.append(
            FactorInputRow(
                as_of_date=as_of_date,
                symbol=candidate.symbol,
                sector=sector,
                **values,
            )
        )
        legacy_scores[candidate.symbol] = Decimal(candidate.composite_score)

    return CandidateAdapterResult(
        rows=rows,
        legacy_scores=legacy_scores,
        missing_factor_count_by_symbol=missing_by_symbol,
        sectors=sectors,
        input_fingerprint=candidate_shadow_input_fingerprint(
            candidates,
            as_of_date=as_of_date,
            sectors=sectors,
        ),
    )
