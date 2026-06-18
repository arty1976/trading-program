"""P3-03C: BUY/SELL low-confidence hard fail policy tests.

BUY and SELL are capital-moving decisions that must fail-closed when
confidence is below threshold. HOLD/REDUCE/EXIT continue as WARN.
"""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.validator import AIDecisionValidator
from backend.config import Settings
from backend.risk.risk_result import RiskGuardResult
from backend.trading.pipeline import run_trading_pipeline
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 18, 9, 0, tzinfo=KST)


def decision_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "symbol": "005930",
        "decision": "BUY",
        "confidence": 0.85,
        "target_weight": 0.05,
        "max_order_value": 1_000_000,
        "valid_until": (FIXED_NOW + timedelta(minutes=10)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
    }
    payload.update(overrides)
    return payload


def fixed_validator() -> AIDecisionValidator:
    return AIDecisionValidator(
        settings=Settings(
            _env_file=None,
            MIN_AI_CONFIDENCE_BUY=0.75,
            MIN_AI_CONFIDENCE_SELL=0.70,
            MIN_AI_CONFIDENCE_HOLD=0.50,
            MIN_AI_CONFIDENCE_REDUCE=0.60,
            MIN_AI_CONFIDENCE_EXIT=0.55,
        ),
        now_provider=lambda: FIXED_NOW,
    )


def pipeline_context(mode: str = TradingMode.DRY_RUN) -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 18),
        trading_mode=mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-18",
            "open_price": 70_000.0,
            "high_price": 71_000.0,
            "low_price": 69_000.0,
            "close_price": 70_000.0,
            "volume": 1_000_000,
            "prev_close_price": 70_000.0,
        },
        portfolio_snapshot={
            "total_equity": 10_000_000.0,
            "cash": 5_000_000.0,
            "current_symbol_weight": 0.0,
            "daily_pnl": 0.0,
            "monthly_pnl": 0.0,
            "max_drawdown": 0.0,
            "pending_orders": [],
        },
        account_snapshot={},
        market_snapshot={
            "avg_trading_value_20d": 1_000_000_000.0,
            "bid_ask_spread_pct": 0.001,
            "volatility_20d": 0.01,
            "is_market_open": True,
            "market_regime": "risk_on",
        },
        source="KRX",
        run_id="run-p3-03c",
        strategy_id="strategy-p3-03c",
    )


# ── Unit: validator.evaluate() ────────────────────────────────────


def test_buy_low_confidence_is_fail():
    result = fixed_validator().evaluate(decision_payload(decision="BUY", confidence=0.70))

    assert result.status == "FAIL"
    assert not result.is_allowed
    assert result.violation_codes == ["AI_CONFIDENCE_BELOW_BUY_THRESHOLD"]


def test_sell_low_confidence_is_fail():
    result = fixed_validator().evaluate(decision_payload(decision="SELL", confidence=0.65))

    assert result.status == "FAIL"
    assert not result.is_allowed
    assert result.violation_codes == ["AI_CONFIDENCE_BELOW_SELL_THRESHOLD"]


def test_hold_low_confidence_is_warn():
    result = fixed_validator().evaluate(decision_payload(decision="HOLD", confidence=0.45))

    assert result.status == "WARN"
    assert result.is_allowed
    assert result.warnings == ["AI_CONFIDENCE_BELOW_HOLD_THRESHOLD"]
    assert result.validated_decision is not None


def test_reduce_low_confidence_is_warn():
    result = fixed_validator().evaluate(decision_payload(decision="REDUCE", confidence=0.55))

    assert result.status == "WARN"
    assert result.is_allowed
    assert result.warnings == ["AI_CONFIDENCE_BELOW_REDUCE_THRESHOLD"]


def test_exit_low_confidence_is_warn():
    result = fixed_validator().evaluate(decision_payload(decision="EXIT", confidence=0.50))

    assert result.status == "WARN"
    assert result.is_allowed
    assert result.warnings == ["AI_CONFIDENCE_BELOW_EXIT_THRESHOLD"]


# ── Integration: pipeline blocked ─────────────────────────────────


@pytest.mark.asyncio
async def test_buy_low_confidence_fail_blocks_candidate_risk_oms():
    """BUY confidence FAIL prevents candidate/risk/oms from being called."""
    calls: list[str] = []
    validator = fixed_validator()

    async def signal(ctx: TradingPipelineContext) -> str:
        calls.append("signal")
        return "BUY"

    async def qwen(ctx: TradingPipelineContext, sig: Any) -> Any:
        calls.append("qwen")
        return decision_payload(decision="BUY", confidence=0.70)

    async def ai_validate(ctx: TradingPipelineContext, raw: Any) -> AIDecisionValidationResult:
        calls.append("validator")
        return validator.evaluate(raw, expected_symbol=ctx.symbol)

    async def candidate(ctx: TradingPipelineContext, d: Any) -> dict[str, Any]:
        calls.append("candidate")
        return {"symbol": "005930", "side": "BUY", "quantity": 10, "price": 70_000.0}

    async def risk(ctx: TradingPipelineContext, o: Any) -> RiskGuardResult:
        calls.append("risk")
        return RiskGuardResult.pass_result(original_order=o, adjusted_order=o, audit_event=None)

    async def oms(ctx: TradingPipelineContext, o: Any) -> dict[str, Any]:
        calls.append("oms")
        return {"order_record": "created"}

    result = await run_trading_pipeline(
        pipeline_context(),
        signal,
        qwen,
        candidate,
        oms,
        risk_guard_fn=risk,
        ai_validator_fn=ai_validate,
    )

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert calls == ["signal", "qwen", "validator"]


@pytest.mark.asyncio
async def test_reduce_low_confidence_warn_passes_dry_run_pipeline():
    """REDUCE low-confidence WARN still flows through in dry_run."""
    calls: list[str] = []
    validator = fixed_validator()

    async def signal(ctx: TradingPipelineContext) -> str:
        calls.append("signal")
        return "REDUCE"

    async def qwen(ctx: TradingPipelineContext, sig: Any) -> Any:
        calls.append("qwen")
        return decision_payload(decision="REDUCE", confidence=0.55)

    async def ai_validate(ctx: TradingPipelineContext, raw: Any) -> AIDecisionValidationResult:
        calls.append("validator")
        return validator.evaluate(raw, expected_symbol=ctx.symbol)

    async def candidate(ctx: TradingPipelineContext, d: Any) -> dict[str, Any]:
        calls.append("candidate")
        return {"symbol": "005930", "side": "SELL", "quantity": 5, "price": 70_000.0}

    async def risk(ctx: TradingPipelineContext, o: Any) -> RiskGuardResult:
        calls.append("risk")
        return RiskGuardResult.pass_result(original_order=o, adjusted_order=o, audit_event=None)

    async def oms(ctx: TradingPipelineContext, o: Any) -> dict[str, Any]:
        calls.append("oms")
        return {"order_record": "created"}

    result = await run_trading_pipeline(
        pipeline_context(TradingMode.DRY_RUN),
        signal,
        qwen,
        candidate,
        oms,
        risk_guard_fn=risk,
        ai_validator_fn=ai_validate,
    )

    assert result.status == "WARN"
    assert calls == ["signal", "qwen", "validator", "candidate", "risk", "oms"]
