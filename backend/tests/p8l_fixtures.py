from __future__ import annotations

from functools import lru_cache

from backend.backtest.factor_comparison_models import (
    ComparisonStatus,
    FactorScoringComparisonEvidence,
    factor_comparison_evidence_fingerprint,
)
from backend.tests.p8k_fixtures import (
    P8K_NOW,
    improved_evidence,
    not_improved_evidence,
)


P8L_NOW = P8K_NOW


@lru_cache(maxsize=1)
def fail_evidence() -> FactorScoringComparisonEvidence:
    payload = not_improved_evidence().model_dump(mode="python")
    payload.pop("comparison_id")
    payload.pop("generated_at")
    payload.pop("output_fingerprint")
    payload["status"] = ComparisonStatus.FAIL
    payload["reason_codes"] = ["P8K_COMPARISON_FAIL"]
    fingerprint = factor_comparison_evidence_fingerprint(payload)
    return FactorScoringComparisonEvidence(
        comparison_id="FSC-" + fingerprint[:24],
        generated_at=P8L_NOW,
        output_fingerprint=fingerprint,
        **payload,
    )


__all__ = [
    "P8L_NOW",
    "fail_evidence",
    "improved_evidence",
    "not_improved_evidence",
]
