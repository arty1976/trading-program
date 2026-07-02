from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.kis_virtual_risk_policy_builder import (
    build_versioned_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_models import RiskPolicyStatus
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8c_fixtures import (
    complete_policy,
    failed_design_source,
    not_ready_design_source,
    ready_design_source,
    revoked_design_source,
    superseded_design_source,
)


def test_active_ready_design_and_complete_policy_is_ready():
    evidence = build_versioned_risk_policy(
        ready_design_source(), complete_policy(), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.RISK_POLICY_READY
    assert evidence.missing_fields == []
    assert evidence.invalid_fields == []


def test_missing_threshold_is_not_ready():
    evidence = build_versioned_risk_policy(
        ready_design_source(),
        complete_policy(max_daily_notional_krw=None),
        now=P7I_NOW,
    )
    assert evidence.status is RiskPolicyStatus.NOT_READY
    assert "MAX_DAILY_NOTIONAL_KRW" in evidence.missing_fields


@pytest.mark.parametrize(
    "field",
    [
        "max_order_notional_krw",
        "max_batch_notional_krw",
        "max_daily_notional_krw",
        "max_symbol_exposure_pct",
        "max_sector_exposure_pct",
        "max_loss_limit_krw",
        "max_open_orders",
        "min_cash_buffer_krw",
        "max_price_deviation_bps",
        "max_stale_quote_seconds",
    ],
)
def test_invalid_non_positive_threshold_is_fail(field):
    evidence = build_versioned_risk_policy(
        ready_design_source(), complete_policy(**{field: 0}), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.FAIL
    assert field.upper() in evidence.invalid_fields


def test_invalid_effective_until_is_fail():
    evidence = build_versioned_risk_policy(
        ready_design_source(),
        complete_policy(effective_until=P7I_NOW - timedelta(seconds=1)),
        now=P7I_NOW,
    )
    assert evidence.status is RiskPolicyStatus.FAIL
    assert "EFFECTIVE_UNTIL" in evidence.invalid_fields


def test_empty_market_sessions_is_not_ready():
    evidence = build_versioned_risk_policy(
        ready_design_source(), complete_policy(allowed_market_sessions=[]), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.NOT_READY
    assert "ALLOWED_MARKET_SESSIONS" in evidence.missing_fields


@pytest.mark.parametrize("source_factory", [revoked_design_source, superseded_design_source])
def test_inactive_design_is_not_ready(source_factory):
    evidence = build_versioned_risk_policy(
        source_factory(), complete_policy(), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.NOT_READY


def test_missing_review_design_is_not_ready():
    evidence = build_versioned_risk_policy(
        not_ready_design_source(), complete_policy(), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.NOT_READY


def test_failed_design_is_fail():
    evidence = build_versioned_risk_policy(
        failed_design_source(), complete_policy(), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.FAIL
