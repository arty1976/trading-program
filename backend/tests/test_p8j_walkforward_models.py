from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.backtest.walkforward_models import (
    SplitMode,
    walkforward_evidence_fingerprint,
)
from backend.backtest.walkforward_engine import compute_split_ranges
from backend.tests.p8j_fixtures import dataset_config, run_robust, walkforward_config


def test_rolling_splits_do_not_overlap():
    ranges = compute_split_ranges(300, SplitMode.ROLLING, train_days=120, test_days=60, step_days=60)
    assert ranges == [(0, 120, 120, 180), (60, 180, 180, 240), (120, 240, 240, 300)]
    for _, train_end, test_start, _ in ranges:
        assert test_start >= train_end


def test_anchored_splits_grow_train_window():
    ranges = compute_split_ranges(300, SplitMode.ANCHORED, train_days=120, test_days=60, step_days=60)
    assert all(train_start == 0 for train_start, _, _, _ in ranges)
    assert ranges[0][1] < ranges[1][1] < ranges[2][1]


def test_insufficient_dates_yield_no_splits():
    assert compute_split_ranges(120, SplitMode.ROLLING, train_days=120, test_days=60, step_days=60) == []


def test_seed_must_match_dataset_config():
    with pytest.raises(ValidationError, match="seed must equal"):
        walkforward_config(seed=999)


def test_unknown_sensitivity_parameter_is_rejected():
    with pytest.raises(ValidationError, match="unknown sensitivity parameters"):
        walkforward_config(sensitivity_parameters=["not_a_parameter"])


def test_evidence_id_is_content_addressed():
    evidence = run_robust()
    fingerprint = walkforward_evidence_fingerprint(evidence)
    assert evidence.output_fingerprint == fingerprint
    assert evidence.walkforward_id == "WFR-" + fingerprint[:24]
