"""P8E deterministic no-submit pre-trade risk evaluator."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    assert_active_risk_policy_source_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    ActiveRiskPolicySource,
    CandidateOrderDraft,
    CandidateOrderSide,
    KisVirtualPretradeRiskEvidence,
    NoSubmitPretradeStatus,
    PretradeCheckResult,
    PretradeRiskStatus,
    RiskEvaluationContext,
    kis_virtual_pretrade_risk_fingerprint,
    risk_evaluation_context_fingerprint,
)


class VirtualPretradeRiskBuildError(RuntimeError):
    """Raised when P8E cannot produce trustworthy evaluation evidence."""


def evaluate_pretrade_risk(
    source: ActiveRiskPolicySource,
    candidates: list[CandidateOrderDraft],
    context: RiskEvaluationContext,
    *,
    now: datetime,
) -> KisVirtualPretradeRiskEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualPretradeRiskBuildError("P8E_TIME_NOT_AWARE")
    # Active-policy safety propagates its own contract error (e.g. NOT_ACTIVE).
    assert_active_risk_policy_source_safe(source)
    try:
        candidates = [
            CandidateOrderDraft.model_validate(item.model_dump(mode="python"))
            for item in candidates
        ]
        context = RiskEvaluationContext.model_validate(
            context.model_dump(mode="python")
        )
    except Exception as exc:
        raise VirtualPretradeRiskBuildError("P8E_INPUT_UNSAFE") from exc
    if not candidates:
        raise VirtualPretradeRiskBuildError("P8E_NO_CANDIDATES")

    _assert_policy_effective(source, context.now)

    policy = source.policy
    batch_notional = sum((item.notional_krw for item in candidates), Decimal(0))
    buy_notional = sum(
        (item.notional_krw for item in candidates if item.side is CandidateOrderSide.BUY),
        Decimal(0),
    )

    results: list[PretradeCheckResult] = []

    def add(name, evaluated, passed, reason_code, detail="", missing=False):
        results.append(
            PretradeCheckResult(
                check_name=name,
                evaluated=evaluated,
                passed=passed,
                missing_context=missing,
                reason_code=reason_code,
                detail=detail,
            )
        )

    # Always-on threshold evaluations.
    over_order = [
        item.internal_order_id
        for item in candidates
        if item.notional_krw > policy.max_order_notional_krw
    ]
    add(
        "max_order_notional",
        True,
        not over_order,
        "P8E_MAX_ORDER_NOTIONAL_OK" if not over_order else "P8E_MAX_ORDER_NOTIONAL_EXCEEDED",
        detail=",".join(over_order),
    )
    add(
        "max_batch_notional",
        True,
        batch_notional <= policy.max_batch_notional_krw,
        "P8E_MAX_BATCH_NOTIONAL_OK"
        if batch_notional <= policy.max_batch_notional_krw
        else "P8E_MAX_BATCH_NOTIONAL_EXCEEDED",
    )
    projected_daily = context.daily_notional_used_krw + batch_notional
    add(
        "max_daily_notional",
        True,
        projected_daily <= policy.max_daily_notional_krw,
        "P8E_MAX_DAILY_NOTIONAL_OK"
        if projected_daily <= policy.max_daily_notional_krw
        else "P8E_MAX_DAILY_NOTIONAL_EXCEEDED",
    )
    add(
        "max_symbol_exposure",
        True,
        context.current_symbol_exposure_pct <= policy.max_symbol_exposure_pct,
        "P8E_MAX_SYMBOL_EXPOSURE_OK"
        if context.current_symbol_exposure_pct <= policy.max_symbol_exposure_pct
        else "P8E_MAX_SYMBOL_EXPOSURE_EXCEEDED",
    )
    add(
        "max_sector_exposure",
        True,
        context.current_sector_exposure_pct <= policy.max_sector_exposure_pct,
        "P8E_MAX_SECTOR_EXPOSURE_OK"
        if context.current_sector_exposure_pct <= policy.max_sector_exposure_pct
        else "P8E_MAX_SECTOR_EXPOSURE_EXCEEDED",
    )
    add(
        "max_loss_limit",
        True,
        context.realized_loss_today_krw <= policy.max_loss_limit_krw,
        "P8E_MAX_LOSS_LIMIT_OK"
        if context.realized_loss_today_krw <= policy.max_loss_limit_krw
        else "P8E_MAX_LOSS_LIMIT_EXCEEDED",
    )
    projected_open = context.open_order_count + len(candidates)
    add(
        "max_open_orders",
        True,
        projected_open <= policy.max_open_orders,
        "P8E_MAX_OPEN_ORDERS_OK"
        if projected_open <= policy.max_open_orders
        else "P8E_MAX_OPEN_ORDERS_EXCEEDED",
    )
    add(
        "allowed_market_session",
        True,
        context.market_session in policy.allowed_market_sessions,
        "P8E_MARKET_SESSION_OK"
        if context.market_session in policy.allowed_market_sessions
        else "P8E_MARKET_SESSION_NOT_ALLOWED",
        detail=context.market_session,
    )

    # Price deviation requires a live quote price (fail-closed if missing).
    if context.quote_price_krw is None:
        add(
            "price_deviation",
            True,
            False,
            "P8E_PRICE_DEVIATION_CONTEXT_MISSING",
            detail="quote_price_krw",
            missing=True,
        )
    else:
        over_dev = [
            item.internal_order_id
            for item in candidates
            if _deviation_bps(item.limit_price_krw, context.quote_price_krw)
            > policy.max_price_deviation_bps
        ]
        add(
            "price_deviation",
            True,
            not over_dev,
            "P8E_PRICE_DEVIATION_OK" if not over_dev else "P8E_PRICE_DEVIATION_EXCEEDED",
            detail=",".join(over_dev),
        )

    # Stale quote requires a quote timestamp (fail-closed if missing).
    if context.quote_timestamp is None:
        add(
            "stale_quote",
            True,
            False,
            "P8E_STALE_QUOTE_CONTEXT_MISSING",
            detail="quote_timestamp",
            missing=True,
        )
    else:
        age_seconds = (context.now - context.quote_timestamp).total_seconds()
        fresh = 0 <= age_seconds <= policy.max_stale_quote_seconds
        add(
            "stale_quote",
            True,
            fresh,
            "P8E_STALE_QUOTE_OK" if fresh else "P8E_STALE_QUOTE_EXCEEDED",
            detail=str(age_seconds),
        )

    # Flag-gated checks (all required for an ACTIVE_READY_CANDIDATE policy).
    if policy.price_band_check_required:
        if context.upper_price_limit_krw is None or context.lower_price_limit_krw is None:
            add(
                "price_band",
                True,
                False,
                "P8E_PRICE_BAND_CONTEXT_MISSING",
                detail="price_limits",
                missing=True,
            )
        else:
            out_band = [
                item.internal_order_id
                for item in candidates
                if not (
                    context.lower_price_limit_krw
                    <= item.limit_price_krw
                    <= context.upper_price_limit_krw
                )
            ]
            add(
                "price_band",
                True,
                not out_band,
                "P8E_PRICE_BAND_OK" if not out_band else "P8E_PRICE_BAND_VIOLATION",
                detail=",".join(out_band),
            )

    if policy.trading_halt_check_required:
        add(
            "trading_halt",
            True,
            not context.trading_halt_flag,
            "P8E_TRADING_HALT_OK"
            if not context.trading_halt_flag
            else "P8E_TRADING_HALT_ACTIVE",
        )

    if policy.duplicate_order_check_required:
        dupes = [
            item.internal_order_id
            for item in candidates
            if item.client_intent_ref in context.duplicate_order_refs
        ]
        add(
            "duplicate_order",
            True,
            not dupes,
            "P8E_DUPLICATE_ORDER_OK" if not dupes else "P8E_DUPLICATE_ORDER_DETECTED",
            detail=",".join(dupes),
        )

    if policy.pending_order_conflict_check_required:
        conflicts = [
            item.internal_order_id
            for item in candidates
            if item.symbol in context.pending_order_symbols
        ]
        add(
            "pending_order_conflict",
            True,
            not conflicts,
            "P8E_PENDING_CONFLICT_OK"
            if not conflicts
            else "P8E_PENDING_CONFLICT_DETECTED",
            detail=",".join(conflicts),
        )

    if policy.holdings_available_check_required:
        sell_by_symbol: dict[str, int] = {}
        for item in candidates:
            if item.side is CandidateOrderSide.SELL:
                sell_by_symbol[item.symbol] = (
                    sell_by_symbol.get(item.symbol, 0) + item.quantity
                )
        short = [
            symbol
            for symbol, needed in sell_by_symbol.items()
            if context.holdings_by_symbol.get(symbol, 0) < needed
        ]
        add(
            "holdings_available",
            True,
            not short,
            "P8E_HOLDINGS_AVAILABLE_OK"
            if not short
            else "P8E_HOLDINGS_UNAVAILABLE",
            detail=",".join(short),
        )

    if policy.cash_available_check_required:
        spendable = context.available_cash_krw - policy.min_cash_buffer_krw
        add(
            "cash_available",
            True,
            buy_notional <= spendable,
            "P8E_CASH_AVAILABLE_OK"
            if buy_notional <= spendable
            else "P8E_CASH_UNAVAILABLE",
            detail=str(spendable),
        )

    if policy.kill_switch_required:
        add(
            "kill_switch",
            True,
            not context.kill_switch_active,
            "P8E_KILL_SWITCH_OK"
            if not context.kill_switch_active
            else "P8E_KILL_SWITCH_ACTIVE",
        )

    missing = sorted(
        {item.check_name.upper() for item in results if item.missing_context}
    )
    breaches = [item for item in results if item.evaluated and not item.passed]

    reasons = ["P8E_EVALUATION_ONLY_NO_SUBMIT"]
    reasons.extend(item.reason_code for item in breaches)
    if missing:
        status = PretradeRiskStatus.FAIL
        reasons.append("P8E_CONTEXT_INCOMPLETE")
    elif breaches:
        status = PretradeRiskStatus.RISK_REJECT
    else:
        status = PretradeRiskStatus.RISK_PASS
        reasons.append("P8E_ALL_CHECKS_PASSED")

    payload = {
        "status": status.value,
        "policy_id": source.policy_id,
        "policy_version": source.policy_version,
        "policy_output_fingerprint": source.output_fingerprint,
        "source_fingerprint": source.source_fingerprint,
        "candidates": candidates,
        "draft_fingerprints": [item.draft_fingerprint for item in candidates],
        "batch_notional_krw": batch_notional,
        "context_fingerprint": risk_evaluation_context_fingerprint(context),
        "check_results": results,
        "reason_codes": sorted(set(reasons)),
        "missing_context": missing,
        "no_submit_status": NoSubmitPretradeStatus(),
        "next_step_recommendation": "P8F_PRETRADE_RISK_PERSISTENCE_REVIEW_ONLY",
        "network_calls": 0,
        "virtual_execution_allowed": False,
        "order_submission_allowed": False,
        "hashkey_allowed": False,
        "signing_allowed": False,
        "cash_order_allowed": False,
        "oms_submit_allowed": False,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    fingerprint = kis_virtual_pretrade_risk_fingerprint(payload)
    return KisVirtualPretradeRiskEvidence(
        pretrade_risk_id="PRE-" + fingerprint[:24],
        generated_at=now,
        output_fingerprint=fingerprint,
        **payload,
    )


def _deviation_bps(limit_price: Decimal, quote_price: Decimal) -> Decimal:
    return abs(limit_price - quote_price) / quote_price * Decimal(10_000)


def _assert_policy_effective(source: ActiveRiskPolicySource, now: datetime) -> None:
    if now < source.effective_from:
        raise VirtualPretradeRiskBuildError("P8E_POLICY_NOT_YET_EFFECTIVE")
    if source.effective_until is not None and now >= source.effective_until:
        raise VirtualPretradeRiskBuildError("P8E_POLICY_EXPIRED")


build_kis_virtual_pretrade_risk = evaluate_pretrade_risk
