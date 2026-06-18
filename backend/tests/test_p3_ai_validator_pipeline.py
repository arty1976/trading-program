from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from backend.ai.validator import AIDecisionPayload
from backend.risk.risk_result import RiskGuardResult
from backend.trading.pipeline import run_trading_pipeline
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")


def valid_decision(**overrides: Any) -> dict[str, Any]:
    decision = {
        "symbol": "005930",
        "decision": "BUY",
        "confidence": 0.85,
        "target_weight": 0.05,
        "max_order_value": 1_000_000,
        "valid_until": (datetime.now(KST) + timedelta(minutes=10)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
    }
    decision.update(overrides)
    return decision


def context(mode: str = TradingMode.DRY_RUN) -> TradingPipelineContext:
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
        run_id="run-p3-03",
        strategy_id="strategy-p3-03",
    )


class Tracker:
    def __init__(self, qwen_result: Any | None = None):
        self.calls: list[str] = []
        self.qwen_result = qwen_result if qwen_result is not None else valid_decision()
        self.candidate_decision: Any | None = None

    async def signal(self, pipeline_context: TradingPipelineContext) -> str:
        self.calls.append("signal")
        return "BUY"

    async def qwen(self, pipeline_context: TradingPipelineContext, signal: Any) -> Any:
        self.calls.append("qwen")
        return self.qwen_result

    async def validator(
        self,
        pipeline_context: TradingPipelineContext,
        raw_decision: Any,
    ) -> dict[str, Any]:
        self.calls.append("validator")
        return raw_decision

    async def candidate(
        self,
        pipeline_context: TradingPipelineContext,
        decision: Any,
    ) -> dict[str, Any]:
        self.calls.append("candidate")
        self.candidate_decision = decision
        return {
            "symbol": "005930",
            "side": "BUY",
            "quantity": 10,
            "price": 70_000.0,
            "order_value": 700_000.0,
            "target_weight": 0.07,
            "order_type": "LIMIT",
            "client_order_id": "p3-03-order",
        }

    async def risk(
        self,
        pipeline_context: TradingPipelineContext,
        candidate_order: Any,
    ) -> RiskGuardResult:
        self.calls.append("risk")
        return RiskGuardResult.pass_result(
            original_order=candidate_order,
            adjusted_order=candidate_order,
            audit_event=None,
        )

    async def oms(self, pipeline_context: TradingPipelineContext, order: Any) -> dict[str, Any]:
        self.calls.append("oms")
        return {"order_record": "created"}


async def run_tracker(tracker: Tracker, mode: str = TradingMode.DRY_RUN):
    return await run_trading_pipeline(
        context(mode),
        tracker.signal,
        tracker.qwen,
        tracker.candidate,
        tracker.oms,
        risk_guard_fn=tracker.risk,
        ai_validator_fn=tracker.validator,
    )


@pytest.mark.asyncio
async def test_validator_runs_between_qwen_and_candidate_order():
    tracker = Tracker()

    result = await run_tracker(tracker)

    assert result.status == "PASS"
    assert tracker.calls == ["signal", "qwen", "validator", "candidate", "risk", "oms"]
    assert isinstance(result.validated_decision, AIDecisionPayload)
    assert tracker.candidate_decision["valid_until"].endswith("+09:00")
    assert result.ai_validation_event is not None
    assert result.ai_validation_event.event_type == "AI_DECISION_VALIDATION_PASS"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid_decision",
    [
        {"decision": "BUY"},
        valid_decision(valid_until="2026-06-17T09:00:00+09:00"),
        valid_decision(symbol="000660"),
        valid_decision(confidence=0.69),
        valid_decision(reason_codes=["UNREGISTERED_REASON"]),
    ],
)
async def test_invalid_ai_decision_blocks_candidate_risk_and_oms(invalid_decision):
    tracker = Tracker(invalid_decision)

    result = await run_tracker(tracker)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "validator"]
    assert result.ai_validation_event is not None
    assert result.ai_validation_event.event_type == "AI_DECISION_VALIDATION_BLOCKED"


@pytest.mark.asyncio
async def test_invalid_ai_decision_blocks_every_trading_mode():
    for mode in (
        TradingMode.DRY_RUN,
        TradingMode.PAPER_TRADING,
        TradingMode.KIS_VIRTUAL,
        TradingMode.LIVE_APPROVAL,
        TradingMode.LIVE_AUTO,
    ):
        tracker = Tracker(valid_decision(symbol="000660"))

        result = await run_tracker(tracker, mode)

        assert result.status == "BLOCKED"
        assert tracker.calls == ["signal", "qwen", "validator"]


@pytest.mark.asyncio
async def test_hold_is_validated_before_pipeline_stops():
    tracker = Tracker(valid_decision(decision="HOLD"))

    result = await run_tracker(tracker)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "QWEN_DECISION_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "validator"]
    assert result.validated_decision is not None
    assert result.validated_decision.decision == "HOLD"


@pytest.mark.asyncio
async def test_validator_runtime_exception_fails_closed():
    tracker = Tracker()

    async def broken_validator(
        pipeline_context: TradingPipelineContext,
        raw_decision: Any,
    ) -> Any:
        tracker.calls.append("validator")
        raise RuntimeError("validator unavailable")

    result = await run_trading_pipeline(
        context(),
        tracker.signal,
        tracker.qwen,
        tracker.candidate,
        tracker.oms,
        risk_guard_fn=tracker.risk,
        ai_validator_fn=broken_validator,
    )

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert "validator unavailable" in result.reason
    assert tracker.calls == ["signal", "qwen", "validator"]
