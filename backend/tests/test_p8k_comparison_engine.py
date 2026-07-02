from __future__ import annotations

from backend.backtest.factor_comparison_engine import run_factor_comparison
from backend.backtest.factor_comparison_models import ComparisonStatus
from backend.tests.p8k_fixtures import (
    P8K_NOW,
    comparison_config,
    improved_evidence,
    not_improved_evidence,
)


def test_improved_verdict():
    evidence = improved_evidence()
    assert evidence.status is ComparisonStatus.IMPROVED
    assert evidence.improved_seed_ratio >= evidence_min_ratio()
    assert evidence.seed_count == 4
    assert evidence.network_calls == 0
    assert evidence.submitted is False
    assert evidence.order_submission_allowed is False


def test_same_policy_is_not_improved():
    assert not_improved_evidence().status is ComparisonStatus.NOT_IMPROVED


def test_insufficient_seeds_fail():
    evidence = run_factor_comparison(comparison_config(seeds=[7]), now=P8K_NOW)
    assert evidence.status is ComparisonStatus.FAIL
    assert "P8K_INSUFFICIENT_SEEDS" in evidence.reason_codes


def test_deterministic_fingerprint():
    assert improved_evidence().output_fingerprint == run_factor_comparison(
        comparison_config(), now=P8K_NOW
    ).output_fingerprint


def test_paired_runs_share_dataset_but_differ_by_policy():
    evidence = improved_evidence()
    for seed_result in evidence.seed_results:
        # Same underlying multi-factor dataset, different scored walk-forward ids.
        assert seed_result.dataset_fingerprint
        assert (
            seed_result.baseline_walkforward_id != seed_result.improved_walkforward_id
        )
    assert len(evidence.seed_results) == evidence.seed_count
    assert len(evidence.factor_ic_table) == 6


def evidence_min_ratio():
    from decimal import Decimal

    return Decimal("0.67")
