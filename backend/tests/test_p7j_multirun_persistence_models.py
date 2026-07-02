from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_multirun_persistence_contracts import assert_multirun_persistable
from backend.portfolio.kis_virtual_multirun_persistence_models import multirun_metrics_fingerprint, multirun_policy_fingerprint
from backend.tests.p7j_fixtures import readiness_bundle


def test_ready_bundle_has_deterministic_policy_and_metrics_fingerprints():
    evidence, companions = readiness_bundle()
    assert_multirun_persistable(evidence, companions)
    assert len(multirun_policy_fingerprint(evidence)) == 64
    assert len(multirun_metrics_fingerprint(evidence)) == 64


def test_missing_metric_companion_fails_closed():
    evidence, companions = readiness_bundle()
    with pytest.raises(Exception, match="RUN_COUNT"):
        assert_multirun_persistable(evidence, companions[:-1])
