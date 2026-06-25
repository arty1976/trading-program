"""P3-T03 Market regime detection modules.

Provides deterministic market regime classification from fixture inputs
with lineage chain support.
"""

from backend.data.regime.detector import (
    RegimeDetectionError,
    RegimeDetector,
    RegimeLineage,
    RegimeResult,
)

__all__ = [
    "RegimeDetectionError",
    "RegimeDetector",
    "RegimeLineage",
    "RegimeResult",
]
