from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.kis_virtual_exit_policy_models import (
    ExitEvaluationStatus,
    ExitTrigger,
)
from backend.tests.p8g_fixtures import (
    P8G_NOW,
    complete_exit_policy,
    evaluate,
    evaluation_context,
    position_snapshot,
)


def _result(evidence):
    return evidence.evaluations[0]


def test_normal_position_holds():
    evidence = evaluate()
    assert evidence.status is ExitEvaluationStatus.HOLD
    assert _result(evidence).primary_trigger is None
    assert evidence.sell_intent_candidates == []


@pytest.mark.parametrize(
    "position,context,trigger",
    [
        (
            position_snapshot(
                current_price_krw="90000", peak_price_since_entry_krw="90000"
            ),
            evaluation_context(),
            ExitTrigger.EXIT_STOP_LOSS,
        ),
        (
            position_snapshot(
                current_price_krw="105000", peak_price_since_entry_krw="120000"
            ),
            evaluation_context(),
            ExitTrigger.EXIT_TRAILING_STOP,
        ),
        (
            position_snapshot(
                current_price_krw="130000", peak_price_since_entry_krw="130000"
            ),
            evaluation_context(),
            ExitTrigger.EXIT_TAKE_PROFIT,
        ),
        (
            position_snapshot(holding_days=31),
            evaluation_context(),
            ExitTrigger.EXIT_MAX_HOLDING,
        ),
        (
            position_snapshot(current_composite_score="0.40"),
            evaluation_context(),
            ExitTrigger.EXIT_SCORE_DECAY,
        ),
        (
            position_snapshot(market_regime="CRISIS"),
            evaluation_context(),
            ExitTrigger.EXIT_REGIME_CRISIS,
        ),
        (
            position_snapshot(),
            evaluation_context(kill_switch_active=True),
            ExitTrigger.EXIT_KILL_SWITCH,
        ),
    ],
)
def test_each_exit_trigger(position, context, trigger):
    evidence = evaluate(positions=[position], context=context)
    assert evidence.status is ExitEvaluationStatus.EXIT_TRIGGERED
    assert _result(evidence).primary_trigger is trigger
    assert evidence.sell_intent_candidates[0].side_hint == "SELL"
    assert evidence.sell_intent_candidates[0].submitted is False


def test_multiple_triggers_follow_strict_priority():
    position = position_snapshot(
        current_price_krw="85000",
        peak_price_since_entry_krw="120000",
        holding_days=40,
        current_composite_score="0.10",
        market_regime="CRISIS",
    )
    evidence = evaluate(
        positions=[position], context=evaluation_context(kill_switch_active=True)
    )
    result = _result(evidence)
    assert result.primary_trigger is ExitTrigger.EXIT_KILL_SWITCH
    assert result.triggers[:3] == [
        ExitTrigger.EXIT_KILL_SWITCH,
        ExitTrigger.EXIT_REGIME_CRISIS,
        ExitTrigger.EXIT_STOP_LOSS,
    ]


def test_stale_quote_fails_closed():
    evidence = evaluate(
        positions=[
            position_snapshot(quote_timestamp=P8G_NOW - timedelta(seconds=6))
        ]
    )
    assert evidence.status is ExitEvaluationStatus.FAIL
    assert "STALE_QUOTE" in _result(evidence).invalid_fields


@pytest.mark.parametrize(
    "positions,context",
    [
        ([position_snapshot(avg_price_krw=None)], evaluation_context()),
        ([position_snapshot()], evaluation_context(now=None)),
        ([], evaluation_context()),
    ],
)
def test_missing_position_or_context_fails_closed(positions, context):
    evidence = evaluate(positions=positions, context=context)
    assert evidence.status is ExitEvaluationStatus.FAIL


def test_expected_fingerprint_mismatch_fails_closed():
    evidence = evaluate(
        context=evaluation_context(expected_policy_fingerprint="f" * 64)
    )
    assert evidence.status is ExitEvaluationStatus.FAIL


def test_policy_not_ready_and_fail_propagate():
    not_ready = evaluate(policy=complete_exit_policy(stop_loss_pct=None))
    failed = evaluate(policy=complete_exit_policy(stop_loss_pct="0.1"))
    assert not_ready.status is ExitEvaluationStatus.NOT_READY
    assert failed.status is ExitEvaluationStatus.FAIL


def test_exit_policy_effective_window_blocks_evaluation():
    future = evaluate(
        policy=complete_exit_policy(
            effective_from=P8G_NOW + timedelta(days=1),
            effective_until=P8G_NOW + timedelta(days=10),
        )
    )
    expired = evaluate(
        policy=complete_exit_policy(
            effective_from=P8G_NOW - timedelta(days=10),
            effective_until=P8G_NOW - timedelta(days=1),
        )
    )
    assert future.status is ExitEvaluationStatus.NOT_READY
    assert expired.status is ExitEvaluationStatus.NOT_READY


def test_output_fingerprint_ignores_generation_timestamp():
    first = evaluate(now=P8G_NOW)
    second = evaluate(now=P8G_NOW + timedelta(seconds=1))
    assert first.output_fingerprint == second.output_fingerprint
