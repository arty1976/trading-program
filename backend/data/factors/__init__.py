"""P3-T03 Factor calculation modules.

Provides deterministic factor score computation from collector fixture data
and universe output with lineage chain support.
"""

from backend.data.factors.calculator import (
    FactorCalculationError,
    FactorCalculator,
    FactorLineage,
)

__all__ = [
    "FactorCalculationError",
    "FactorCalculator",
    "FactorLineage",
]
