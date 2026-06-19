import pytest
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode
from backend.trading.pipeline import run_trading_pipeline, PipelineResult
from backend.data.quality_guard import DataQualityError
from backend.security.masking import mask_string

KST = ZoneInfo("Asia/Seoul")


def valid_ai_decision(decision: str = "BUY") -> dict[str, Any]:
    return {
        "symbol": "005930",
        "decision": decision,
        "confidence": 0.85,
        "target_weight": 0.07,
        "max_order_value": 1_000_000,
        "valid_until": (datetime.now(KST) + timedelta(minutes=10)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
    }

class MockPipelineTracker:
    def __init__(self):
        self.calls = []
        self.signal_return = "BUY"
        self.qwen_return = valid_ai_decision()
        self.candidate_return = {
            "symbol": "005930",
            "side": "BUY",
            "quantity": 10,
            "price": 70000.0,
            "order_value": 700000.0,
            "target_weight": 0.07,
            "order_type": "LIMIT",
            "client_order_id": "dummy-client-order",
        }
        self.oms_return = {"order_record": "created"}

    async def signal_engine(self, context: TradingPipelineContext) -> Any:
        self.calls.append("signal")
        return self.signal_return

    async def qwen_decision(self, context: TradingPipelineContext, signal: Any) -> Any:
        self.calls.append("qwen")
        return self.qwen_return

    async def candidate_order(self, context: TradingPipelineContext, decision: Any) -> Any:
        self.calls.append("candidate")
        return self.candidate_return

    async def oms_submit(self, context: TradingPipelineContext, order: Any) -> Any:
        self.calls.append("oms")
        return self.oms_return

def get_base_context(trading_mode: str, status: str = "PASS") -> TradingPipelineContext:
    # Build market data based on requested status
    if status == "PASS":
        market_data = {
            "symbol": "005930",
            "trade_date": "2026-06-16",
            "open_price": 70000.0,
            "high_price": 71000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 1000000,
            "prev_close_price": 70000.0,
        }
    elif status == "WARN":
        # Price change > 30% triggers a WARN
        market_data = {
            "symbol": "005930",
            "trade_date": "2026-06-16",
            "open_price": 140000.0,
            "high_price": 145000.0,
            "low_price": 135000.0,
            "close_price": 140000.0,
            "volume": 1000000,
            "prev_close_price": 100000.0,
        }
    else:  # FAIL
        # high_price < low_price triggers a FAIL
        market_data = {
            "symbol": "005930",
            "trade_date": "2026-06-16",
            "open_price": 70000.0,
            "high_price": 60000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 1000000,
            "prev_close_price": 70000.0,
        }
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 16),
        trading_mode=trading_mode,
        market_data=market_data,
        portfolio_snapshot={
            "total_equity": 10_000_000.0,
            "cash": 5_000_000.0,
            "current_positions": {},
            "current_symbol_weight": 0.0,
            "sector_weights": {},
            "theme_weights": {},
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
        run_id="run-123",
        strategy_id="strat-456",
    )

@pytest.mark.asyncio
async def test_pass_data_executes_all_callbacks():
    for mode in [TradingMode.DRY_RUN, TradingMode.PAPER_TRADING, TradingMode.KIS_VIRTUAL]:
        tracker = MockPipelineTracker()
        ctx = get_base_context(mode, "PASS")
        result = await run_trading_pipeline(
            ctx,
            tracker.signal_engine,
            tracker.qwen_decision,
            tracker.candidate_order,
            tracker.oms_submit,
        )
        assert result.status == "PASS"
        assert tracker.calls == ["signal", "qwen", "candidate", "oms"]
        assert result.order_record is not None
        assert result.audit_event is not None
        assert result.audit_event.event_type == "PIPELINE_SUCCESS"

@pytest.mark.asyncio
async def test_fail_data_blocks_all_callbacks():
    for mode in [TradingMode.DRY_RUN, TradingMode.PAPER_TRADING, TradingMode.KIS_VIRTUAL, TradingMode.LIVE_APPROVAL, TradingMode.LIVE_AUTO]:
        tracker = MockPipelineTracker()
        ctx = get_base_context(mode, "FAIL")
        with pytest.raises(DataQualityError):
            await run_trading_pipeline(
                ctx,
                tracker.signal_engine,
                tracker.qwen_decision,
                tracker.candidate_order,
                tracker.oms_submit,
            )
        assert tracker.calls == []

@pytest.mark.asyncio
async def test_warn_data_dry_run_and_paper_trading_allow():
    for mode in [TradingMode.DRY_RUN, TradingMode.PAPER_TRADING, TradingMode.KIS_VIRTUAL]:
        tracker = MockPipelineTracker()
        ctx = get_base_context(mode, "WARN")
        result = await run_trading_pipeline(
            ctx,
            tracker.signal_engine,
            tracker.qwen_decision,
            tracker.candidate_order,
            tracker.oms_submit,
        )
        assert result.status == "WARN"
        assert tracker.calls == ["signal", "qwen", "candidate", "oms"]

@pytest.mark.asyncio
async def test_warn_data_live_auto_blocks_all():
    tracker = MockPipelineTracker()
    ctx = get_base_context(TradingMode.LIVE_AUTO, "WARN")
    with pytest.raises(DataQualityError) as excinfo:
        await run_trading_pipeline(
            ctx,
            tracker.signal_engine,
            tracker.qwen_decision,
            tracker.candidate_order,
            tracker.oms_submit,
        )
    assert "live_auto" in str(excinfo.value)
    assert tracker.calls == []

@pytest.mark.asyncio
async def test_warn_data_live_approval_blocks_oms_only():
    tracker = MockPipelineTracker()
    ctx = get_base_context(TradingMode.LIVE_APPROVAL, "WARN")

    from backend.trading.approval_gate import OperatorApprovalResult
    async def dummy_gate(context, intent):
        return OperatorApprovalResult(
            status="REJECTED",
            reason="Rejected in test",
            approval_id="APP_DQ_WARN_REJ"
        )

    result = await run_trading_pipeline(
        ctx,
        tracker.signal_engine,
        tracker.qwen_decision,
        tracker.candidate_order,
        tracker.oms_submit,
        approval_gate_fn=dummy_gate,
    )
    assert result.status == "BLOCKED"
    assert result.blocked_stage == "OPERATOR_APPROVAL_GATE"
    assert tracker.calls == ["signal", "qwen", "candidate"]
    assert result.order_record is None
    assert result.operator_approval_result is not None
    assert result.operator_approval_result.status == "REJECTED"

@pytest.mark.asyncio
async def test_no_trade_signal_blocks_subsequent_stages():
    tracker = MockPipelineTracker()
    tracker.signal_return = "NO_TRADE"
    ctx = get_base_context(TradingMode.DRY_RUN, "PASS")
    result = await run_trading_pipeline(
        ctx,
        tracker.signal_engine,
        tracker.qwen_decision,
        tracker.candidate_order,
        tracker.oms_submit,
    )
    assert result.status == "BLOCKED"
    assert result.blocked_stage == "SIGNAL_ENGINE_BLOCKED"
    assert tracker.calls == ["signal"]

@pytest.mark.asyncio
async def test_hold_decision_blocks_subsequent_stages():
    tracker = MockPipelineTracker()
    tracker.qwen_return = valid_ai_decision("HOLD")
    ctx = get_base_context(TradingMode.DRY_RUN, "PASS")
    result = await run_trading_pipeline(
        ctx,
        tracker.signal_engine,
        tracker.qwen_decision,
        tracker.candidate_order,
        tracker.oms_submit,
    )
    assert result.status == "BLOCKED"
    assert result.blocked_stage == "QWEN_DECISION_BLOCKED"
    assert tracker.calls == ["signal", "qwen"]

@pytest.mark.asyncio
async def test_candidate_order_none_blocks_oms():
    tracker = MockPipelineTracker()
    tracker.candidate_return = None
    ctx = get_base_context(TradingMode.DRY_RUN, "PASS")
    result = await run_trading_pipeline(
        ctx,
        tracker.signal_engine,
        tracker.qwen_decision,
        tracker.candidate_order,
        tracker.oms_submit,
    )
    assert result.status == "BLOCKED"
    assert result.blocked_stage == "CANDIDATE_ORDER_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "candidate"]

def test_secret_masking_utility():
    assert "********" in mask_string("sk-or-v1-abcdef1234567890")
    assert "********" in mask_string("kis_app_secret=secretkey")
    assert "********-**" in mask_string("12345678-90")
    assert "**********" in mask_string("1234567890")
    assert "normal_var" in mask_string("normal_var=value")
