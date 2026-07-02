from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_exit_policy_builder import (
    build_versioned_exit_policy,
)
from backend.portfolio.kis_virtual_exit_policy_evaluator import evaluate_exit_policy
from backend.portfolio.kis_virtual_exit_policy_models import (
    ExitEvaluationContext,
    ExitPositionSnapshot,
    VersionedExitPolicyContract,
)
from backend.tests.p8e_fixtures import (
    P8E_NOW,
    active_policy_export_document,
    active_policy_source,
)


P8G_NOW = P8E_NOW


def complete_exit_policy(**updates):
    payload = {
        "policy_version": "exit-2026.07-v1",
        "effective_from": P8G_NOW - timedelta(days=1),
        "effective_until": P8G_NOW + timedelta(days=365),
        "stop_loss_pct": "-0.08",
        "take_profit_pct": "0.25",
        "trailing_stop_pct": "-0.10",
        "max_holding_days": 30,
        "score_decay_exit_threshold": "0.40",
        "stale_quote_max_seconds": 5,
        "regime_exit_on_crisis": True,
        "kill_switch_exit_required": True,
    }
    payload.update(updates)
    return VersionedExitPolicyContract.model_validate(payload)


def position_snapshot(**updates):
    payload = {
        "symbol": "005930",
        "quantity": 10,
        "avg_price_krw": "100000",
        "current_price_krw": "105000",
        "peak_price_since_entry_krw": "110000",
        "entry_date": (P8G_NOW - timedelta(days=10)).date(),
        "holding_days": 10,
        "entry_composite_score": "0.80",
        "current_composite_score": "0.75",
        "market_regime": "NEUTRAL",
        "quote_timestamp": P8G_NOW,
    }
    payload.update(updates)
    return ExitPositionSnapshot.model_validate(payload)


def evaluation_context(**updates):
    payload = {"now": P8G_NOW, "kill_switch_active": False}
    payload.update(updates)
    return ExitEvaluationContext.model_validate(payload)


def built_policy(source=None, policy=None, *, now=P8G_NOW):
    source = source or active_policy_source()
    policy = policy or complete_exit_policy()
    return build_versioned_exit_policy(source, policy, now=now)


def evaluate(
    source=None,
    policy=None,
    positions=None,
    context=None,
    *,
    now=P8G_NOW,
):
    source = source or active_policy_source()
    policy_result = (
        policy if hasattr(policy, "exit_policy_id") else built_policy(source, policy, now=now)
    )
    return evaluate_exit_policy(
        source,
        policy_result,
        positions if positions is not None else [position_snapshot()],
        context or evaluation_context(),
        now=now,
    )


def active_parent_export(**updates):
    return active_policy_export_document(**updates)
