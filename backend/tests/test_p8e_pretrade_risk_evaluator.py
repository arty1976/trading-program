from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
)
from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    VirtualPretradeRiskContractError,
)
from backend.portfolio.kis_virtual_pretrade_risk_evaluator import (
    VirtualPretradeRiskBuildError,
    evaluate_pretrade_risk,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import PretradeRiskStatus
from backend.tests.p8e_fixtures import (
    P8E_NOW,
    active_policy_source,
    candidate_draft,
    evaluate,
    passing_context,
)


def _reason(evidence):
    return set(evidence.reason_codes)


def test_valid_candidate_and_active_policy_pass():
    evidence = evaluate()
    assert evidence.status is PretradeRiskStatus.RISK_PASS
    assert "P8E_ALL_CHECKS_PASSED" in _reason(evidence)
    assert evidence.order_submission_allowed is False
    assert evidence.submitted is False


@pytest.mark.parametrize(
    "kwargs, reason_code",
    [
        ({"candidates": [candidate_draft(quantity=200)]}, "P8E_MAX_ORDER_NOTIONAL_EXCEEDED"),
        (
            {"source": active_policy_source(max_batch_notional_krw=500000)},
            "P8E_MAX_BATCH_NOTIONAL_EXCEEDED",
        ),
        (
            {"source": active_policy_source(max_daily_notional_krw=500000)},
            "P8E_MAX_DAILY_NOTIONAL_EXCEEDED",
        ),
        (
            {"context": passing_context(current_symbol_exposure_pct="20")},
            "P8E_MAX_SYMBOL_EXPOSURE_EXCEEDED",
        ),
        (
            {"context": passing_context(current_sector_exposure_pct="40")},
            "P8E_MAX_SECTOR_EXPOSURE_EXCEEDED",
        ),
        (
            {"context": passing_context(realized_loss_today_krw="6000000")},
            "P8E_MAX_LOSS_LIMIT_EXCEEDED",
        ),
        (
            {"context": passing_context(open_order_count=10)},
            "P8E_MAX_OPEN_ORDERS_EXCEEDED",
        ),
        (
            {"context": passing_context(quote_timestamp=P8E_NOW - timedelta(seconds=100))},
            "P8E_STALE_QUOTE_EXCEEDED",
        ),
        (
            {"context": passing_context(market_session="AFTER_HOURS")},
            "P8E_MARKET_SESSION_NOT_ALLOWED",
        ),
        (
            {"context": passing_context(upper_price_limit_krw="60000")},
            "P8E_PRICE_BAND_VIOLATION",
        ),
        (
            {"context": passing_context(trading_halt_flag=True)},
            "P8E_TRADING_HALT_ACTIVE",
        ),
        (
            {"context": passing_context(duplicate_order_refs=["intent-1"])},
            "P8E_DUPLICATE_ORDER_DETECTED",
        ),
        (
            {"context": passing_context(pending_order_symbols=["005930"])},
            "P8E_PENDING_CONFLICT_DETECTED",
        ),
        (
            {"context": passing_context(available_cash_krw="10500000")},
            "P8E_CASH_UNAVAILABLE",
        ),
        (
            {
                "candidates": [candidate_draft(side="SELL")],
                "context": passing_context(holdings_by_symbol={}),
            },
            "P8E_HOLDINGS_UNAVAILABLE",
        ),
        (
            {"context": passing_context(kill_switch_active=True)},
            "P8E_KILL_SWITCH_ACTIVE",
        ),
    ],
)
def test_threshold_and_check_breaches_reject(kwargs, reason_code):
    evidence = evaluate(**kwargs)
    assert evidence.status is PretradeRiskStatus.RISK_REJECT
    assert reason_code in _reason(evidence)


def test_price_deviation_breach_rejects():
    evidence = evaluate(
        candidates=[candidate_draft(limit_price_krw="80000")],
        context=passing_context(quote_price_krw="70000"),
        source=active_policy_source(max_price_deviation_bps=100),
    )
    assert evidence.status is PretradeRiskStatus.RISK_REJECT
    assert "P8E_PRICE_DEVIATION_EXCEEDED" in _reason(evidence)


def test_missing_context_fails_closed():
    evidence = evaluate(context=passing_context(quote_price_krw=None))
    assert evidence.status is PretradeRiskStatus.FAIL
    assert evidence.missing_context
    assert "P8E_CONTEXT_INCOMPLETE" in _reason(evidence)


@pytest.mark.parametrize(
    "lifecycle",
    [
        RiskPolicyPersistenceStatus.REVOKED,
        RiskPolicyPersistenceStatus.SUPERSEDED,
        RiskPolicyPersistenceStatus.NOT_READY,
        RiskPolicyPersistenceStatus.FAIL,
    ],
)
def test_non_active_policy_is_blocked(lifecycle):
    source = active_policy_source(lifecycle_status=lifecycle)
    with pytest.raises(VirtualPretradeRiskContractError, match="NOT_ACTIVE"):
        evaluate_pretrade_risk(
            source, [candidate_draft()], passing_context(), now=P8E_NOW
        )


def test_expired_policy_is_blocked():
    source = active_policy_source(
        effective_from=P8E_NOW - timedelta(days=10),
        effective_until=P8E_NOW - timedelta(days=1),
    )
    with pytest.raises(VirtualPretradeRiskBuildError, match="EXPIRED"):
        evaluate_pretrade_risk(
            source, [candidate_draft()], passing_context(), now=P8E_NOW
        )


def test_not_yet_effective_policy_is_blocked():
    source = active_policy_source(
        effective_from=P8E_NOW + timedelta(days=10),
        effective_until=P8E_NOW + timedelta(days=40),
    )
    with pytest.raises(VirtualPretradeRiskBuildError, match="NOT_YET_EFFECTIVE"):
        evaluate_pretrade_risk(
            source, [candidate_draft()], passing_context(), now=P8E_NOW
        )
