from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.kis_virtual_exit_policy_builder import (
    VirtualExitPolicyBuildError,
    build_versioned_exit_policy,
)
from backend.portfolio.kis_virtual_exit_policy_models import ExitPolicyBuildStatus
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
)
from backend.tests.p8e_fixtures import active_policy_source
from backend.tests.p8g_fixtures import P8G_NOW, complete_exit_policy


def test_complete_policy_is_ready():
    result = build_versioned_exit_policy(
        active_policy_source(), complete_exit_policy(), now=P8G_NOW
    )
    assert result.status is ExitPolicyBuildStatus.READY


def test_missing_threshold_is_not_ready():
    result = build_versioned_exit_policy(
        active_policy_source(),
        complete_exit_policy(stop_loss_pct=None),
        now=P8G_NOW,
    )
    assert result.status is ExitPolicyBuildStatus.NOT_READY
    assert "STOP_LOSS_PCT" in result.missing_fields


@pytest.mark.parametrize(
    "updates,field",
    [
        ({"stop_loss_pct": "0.01"}, "STOP_LOSS_PCT"),
        ({"take_profit_pct": "-0.01"}, "TAKE_PROFIT_PCT"),
        ({"trailing_stop_pct": "0.01"}, "TRAILING_STOP_PCT"),
        ({"max_holding_days": 0}, "MAX_HOLDING_DAYS"),
        ({"score_decay_exit_threshold": "1.1"}, "SCORE_DECAY_EXIT_THRESHOLD"),
        ({"stale_quote_max_seconds": 0}, "STALE_QUOTE_MAX_SECONDS"),
        (
            {
                "effective_from": P8G_NOW,
                "effective_until": P8G_NOW - timedelta(seconds=1),
            },
            "EFFECTIVE_UNTIL",
        ),
    ],
)
def test_invalid_policy_values_fail(updates, field):
    result = build_versioned_exit_policy(
        active_policy_source(), complete_exit_policy(**updates), now=P8G_NOW
    )
    assert result.status is ExitPolicyBuildStatus.FAIL
    assert field in result.invalid_fields


@pytest.mark.parametrize(
    "status",
    [
        RiskPolicyPersistenceStatus.REVOKED,
        RiskPolicyPersistenceStatus.SUPERSEDED,
        RiskPolicyPersistenceStatus.NOT_READY,
        RiskPolicyPersistenceStatus.FAIL,
    ],
)
def test_non_active_parent_policy_is_blocked(status):
    with pytest.raises(VirtualExitPolicyBuildError, match="INPUT_UNSAFE"):
        build_versioned_exit_policy(
            active_policy_source(lifecycle_status=status),
            complete_exit_policy(),
            now=P8G_NOW,
        )


def test_expired_and_not_yet_effective_parent_policy_are_blocked():
    expired = active_policy_source(
        effective_from=P8G_NOW - timedelta(days=10),
        effective_until=P8G_NOW - timedelta(days=1),
    )
    with pytest.raises(VirtualExitPolicyBuildError, match="EXPIRED"):
        build_versioned_exit_policy(expired, complete_exit_policy(), now=P8G_NOW)
    future = active_policy_source(
        effective_from=P8G_NOW + timedelta(days=1),
        effective_until=P8G_NOW + timedelta(days=10),
    )
    with pytest.raises(VirtualExitPolicyBuildError, match="NOT_YET_EFFECTIVE"):
        build_versioned_exit_policy(future, complete_exit_policy(), now=P8G_NOW)
