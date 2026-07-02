from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.backtest.factor_comparison_models import (
    factor_comparison_evidence_fingerprint,
)
from backend.tests.p8k_fixtures import comparison_config, improved_evidence, improved_policy


def test_policy_must_cover_every_factor():
    weights = dict(improved_policy().factor_weights)
    weights.pop("value")
    # Renormalise the remaining weights so only coverage (not the sum) fails.
    from decimal import Decimal

    total = sum(weights.values(), Decimal("0")) or Decimal("1")
    weights = {name: (weight / total) for name, weight in weights.items()}
    from backend.backtest.factor_scoring import FactorScoringPolicy, Normalization

    partial = FactorScoringPolicy(
        policy_version="partial", normalization=Normalization.RANK, factor_weights=weights
    )
    with pytest.raises(ValidationError, match="must cover every factor"):
        comparison_config(improved=partial)


def test_seeds_are_deduplicated():
    config = comparison_config(seeds=[7, 7, 11, 11])
    assert config.seeds == [7, 11]


def test_evidence_id_is_content_addressed():
    evidence = improved_evidence()
    fingerprint = factor_comparison_evidence_fingerprint(evidence)
    assert evidence.output_fingerprint == fingerprint
    assert evidence.comparison_id == "FSC-" + fingerprint[:24]
