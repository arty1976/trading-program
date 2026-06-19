import json
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from backend.logging.audit_events import AuditEvent
from backend.risk.guard import RiskGuard
from backend.risk.risk_policy import RiskPolicy
from backend.risk.risk_result import RiskGuardInput, RiskGuardResult
from backend.security.masking import mask_string
from backend.trading.pipeline import run_trading_pipeline
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")


def valid_order(**overrides: Any) -> dict[str, Any]:
    order = {
        "symbol": "005930",
        "side": "BUY",
        "quantity": 10,
        "price": 70000.0,
        "order_value": 700000.0,
        "target_weight": 0.07,
        "order_type": "LIMIT",
        "client_order_id": "test-client-order",
        "sector": "technology",
        "theme": "semiconductor",
    }
    order.update(overrides)
    return order


def base_context(
    trading_mode: str = TradingMode.DRY_RUN,
    *,
    portfolio_overrides: dict[str, Any] | None = None,
    account_overrides: dict[str, Any] | None = None,
    market_overrides: dict[str, Any] | None = None,
) -> TradingPipelineContext:
    portfolio = {
        "total_equity": 10_000_000.0,
        "cash": 5_000_000.0,
        "current_positions": {},
        "current_symbol_weight": 0.0,
        "sector_weights": {"technology": 0.10},
        "theme_weights": {"semiconductor": 0.10},
        "daily_pnl": 0.0,
        "monthly_pnl": 0.0,
        "max_drawdown": 0.0,
        "pending_orders": [],
    }
    if portfolio_overrides:
        portfolio.update(portfolio_overrides)

    account = {}
    if account_overrides:
        account.update(account_overrides)

    market = {
        "avg_trading_value_20d": 1_000_000_000.0,
        "bid_ask_spread_pct": 0.001,
        "volatility_20d": 0.01,
        "is_market_open": True,
        "market_regime": "risk_on",
    }
    if market_overrides:
        market.update(market_overrides)

    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 16),
        trading_mode=trading_mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-16",
            "open_price": 70000.0,
            "high_price": 71000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 1_000_000,
            "prev_close_price": 70000.0,
        },
        portfolio_snapshot=portfolio,
        account_snapshot=account,
        market_snapshot=market,
        source="KRX",
        run_id="run-p3-02",
        strategy_id="strategy-risk",
    )


def audit_event(
    *,
    event_type: str,
    status: str,
    blocked_stage: str | None = None,
    reason: str | None = None,
    warnings: list[str] | None = None,
) -> AuditEvent:
    return AuditEvent(
        event_type=event_type,
        status=status,
        symbol="005930",
        trading_mode=TradingMode.DRY_RUN,
        blocked_stage=blocked_stage,
        reason=reason,
        warnings=warnings or [],
        run_id="run-p3-02",
        strategy_id="strategy-risk",
    )


def pass_risk_result() -> RiskGuardResult:
    return RiskGuardResult.pass_result(
        original_order=valid_order(),
        adjusted_order=valid_order(),
        audit_event=audit_event(event_type="RISK_GUARD_PASS", status="PASS"),
    )


def warn_risk_result() -> RiskGuardResult:
    return RiskGuardResult.warn_result(
        warnings=["BID_ASK_SPREAD_NEAR_LIMIT"],
        original_order=valid_order(),
        adjusted_order=valid_order(),
        risk_score=10.0,
        audit_event=audit_event(
            event_type="RISK_GUARD_WARN",
            status="WARN",
            warnings=["BID_ASK_SPREAD_NEAR_LIMIT"],
        ),
    )


def fail_risk_result() -> RiskGuardResult:
    return RiskGuardResult.fail_result(
        reason="position weight after order exceeds policy limit",
        violation_codes=["POSITION_WEIGHT_EXCEEDED"],
        warnings=[],
        original_order=valid_order(),
        adjusted_order=None,
        risk_score=25.0,
        audit_event=audit_event(
            event_type="RISK_GUARD_BLOCKED",
            status="FAIL",
            blocked_stage="RISK_GUARD_BLOCKED",
            reason="position weight after order exceeds policy limit",
        ),
    )


class PipelineTracker:
    def __init__(self, risk_result: RiskGuardResult):
        self.calls: list[str] = []
        self.risk_result = risk_result
        self.oms_order: Any | None = None

    async def signal_engine(self, context: TradingPipelineContext) -> str:
        self.calls.append("signal")
        return "BUY"

    async def qwen_decision(self, context: TradingPipelineContext, signal: Any) -> dict[str, Any]:
        self.calls.append("qwen")
        return {
            "symbol": "005930",
            "decision": "BUY",
            "confidence": 0.85,
            "target_weight": 0.07,
            "max_order_value": 1_000_000,
            "valid_until": (datetime.now(KST) + timedelta(minutes=10)).isoformat(),
            "reason_codes": ["POSITIVE_20D_MOMENTUM"],
            "risk_notes": ["CASH_RATIO_SUFFICIENT"],
            "invalidate_if": ["DATA_QUALITY_FAILURE"],
        }

    async def candidate_order(self, context: TradingPipelineContext, decision: Any) -> dict[str, Any]:
        self.calls.append("candidate")
        return valid_order()

    async def risk_guard(
        self, context: TradingPipelineContext, candidate_order: Any
    ) -> RiskGuardResult:
        self.calls.append("risk")
        return self.risk_result

    async def oms_submit(self, context: TradingPipelineContext, order: Any) -> dict[str, Any]:
        self.calls.append("oms")
        self.oms_order = order
        return {"order_record": "created"}


async def run_with_tracker(
    tracker: PipelineTracker,
    trading_mode: str = TradingMode.DRY_RUN,
):
    return await run_trading_pipeline(
        base_context(trading_mode),
        tracker.signal_engine,
        tracker.qwen_decision,
        tracker.candidate_order,
        tracker.oms_submit,
        risk_guard_fn=tracker.risk_guard,
    )


@pytest.mark.asyncio
async def test_risk_pass_calls_all_callbacks_in_order():
    tracker = PipelineTracker(pass_risk_result())

    result = await run_with_tracker(tracker)

    assert result.status == "PASS"
    assert tracker.calls == ["signal", "qwen", "candidate", "risk", "oms"]
    assert result.risk_result is not None
    assert result.risk_result.status == "PASS"
    assert result.risk_event is not None
    assert result.risk_event.event_type == "RISK_GUARD_PASS"
    assert tracker.oms_order == valid_order()


@pytest.mark.asyncio
async def test_risk_fail_blocks_oms_and_records_audit_event():
    tracker = PipelineTracker(fail_risk_result())

    result = await run_with_tracker(tracker)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "RISK_GUARD_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "candidate", "risk"]
    assert result.audit_event is not None
    assert result.audit_event.event_type == "RISK_GUARD_BLOCKED"
    assert result.risk_result is not None
    assert result.risk_result.violation_codes == ["POSITION_WEIGHT_EXCEEDED"]


@pytest.mark.asyncio
async def test_risk_fail_blocks_oms_in_all_trading_modes():
    for mode in [
        TradingMode.DRY_RUN,
        TradingMode.PAPER_TRADING,
        TradingMode.KIS_VIRTUAL,
        TradingMode.LIVE_APPROVAL,
        TradingMode.LIVE_AUTO,
    ]:
        tracker = PipelineTracker(fail_risk_result())

        result = await run_with_tracker(tracker, mode)

        assert result.status == "BLOCKED"
        assert result.blocked_stage == "RISK_GUARD_BLOCKED"
        assert tracker.calls == ["signal", "qwen", "candidate", "risk"]


@pytest.mark.asyncio
async def test_risk_warn_allows_oms_in_non_auto_live_modes():
    for mode in [
        TradingMode.DRY_RUN,
        TradingMode.PAPER_TRADING,
        TradingMode.KIS_VIRTUAL,
    ]:
        tracker = PipelineTracker(warn_risk_result())

        result = await run_with_tracker(tracker, mode)

        assert result.status == "WARN"
        assert tracker.calls == ["signal", "qwen", "candidate", "risk", "oms"]
        assert result.risk_event is not None
        assert result.risk_event.event_type == "RISK_GUARD_WARN"


@pytest.mark.asyncio
async def test_risk_warn_live_approval_requires_manual_approval_without_oms():
    # In live_approval mode, Risk Guard WARN proceeds to OperatorApprovalGate.
    # If the gate returns REJECTED, it blocks OMS and returns BLOCKED.
    tracker = PipelineTracker(warn_risk_result())

    from backend.trading.approval_gate import OperatorApprovalResult
    async def dummy_gate(context, intent):
        return OperatorApprovalResult(
            status="REJECTED",
            reason="Rejected in test",
            approval_id="APP_RISK_WARN_REJ"
        )

    result = await run_trading_pipeline(
        base_context(TradingMode.LIVE_APPROVAL),
        tracker.signal_engine,
        tracker.qwen_decision,
        tracker.candidate_order,
        tracker.oms_submit,
        risk_guard_fn=tracker.risk_guard,
        approval_gate_fn=dummy_gate,
    )

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "OPERATOR_APPROVAL_GATE"
    assert tracker.calls == ["signal", "qwen", "candidate", "risk"]
    assert result.operator_approval_result is not None
    assert result.operator_approval_result.status == "REJECTED"


@pytest.mark.asyncio
async def test_risk_warn_live_auto_blocks_without_oms():
    tracker = PipelineTracker(warn_risk_result())

    result = await run_with_tracker(tracker, TradingMode.LIVE_AUTO)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "RISK_GUARD_WARN_LIVE_AUTO_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "candidate", "risk"]
    assert result.audit_event is not None
    assert result.audit_event.event_type == "RISK_GUARD_BLOCKED"


def evaluate_with_real_guard(
    *,
    order_overrides: dict[str, Any] | None = None,
    portfolio_overrides: dict[str, Any] | None = None,
    market_overrides: dict[str, Any] | None = None,
) -> RiskGuardResult:
    ctx = base_context(
        portfolio_overrides=portfolio_overrides,
        market_overrides=market_overrides,
    )
    risk_input = RiskGuardInput(
        symbol=ctx.symbol,
        trading_mode=ctx.trading_mode,
        candidate_order=valid_order(**(order_overrides or {})),
        qwen_decision={"decision": "BUY"},
        portfolio_snapshot=ctx.portfolio_snapshot,
        account_snapshot=ctx.account_snapshot,
        market_snapshot=ctx.market_snapshot,
        run_id=ctx.run_id,
        strategy_id=ctx.strategy_id,
    )
    return RiskGuard(policy=RiskPolicy()).evaluate(risk_input)


@pytest.mark.parametrize(
    ("field", "value", "expected_code"),
    [
        ("quantity", 0, "ORDER_QUANTITY_INVALID"),
        ("price", 0, "ORDER_PRICE_INVALID"),
        ("order_value", 0, "ORDER_VALUE_INVALID"),
    ],
)
def test_real_risk_guard_blocks_invalid_order_numbers(
    field: str, value: float, expected_code: str
):
    result = evaluate_with_real_guard(order_overrides={field: value})

    assert result.status == "FAIL"
    assert expected_code in result.violation_codes


def test_real_risk_guard_blocks_position_weight_exceeded():
    result = evaluate_with_real_guard(
        order_overrides={"order_value": 1_000_000.0},
        portfolio_overrides={"current_symbol_weight": 0.10},
    )

    assert result.status == "FAIL"
    assert "POSITION_WEIGHT_EXCEEDED" in result.violation_codes


def test_real_risk_guard_blocks_cash_ratio_too_low():
    result = evaluate_with_real_guard(
        order_overrides={"order_value": 1_000_000.0},
        portfolio_overrides={"cash": 1_500_000.0},
    )

    assert result.status == "FAIL"
    assert "CASH_RATIO_TOO_LOW" in result.violation_codes


def test_real_risk_guard_blocks_same_symbol_pending_order():
    result = evaluate_with_real_guard(
        portfolio_overrides={
            "pending_orders": [{"symbol": "005930", "client_order_id": "pending-1"}]
        },
    )

    assert result.status == "FAIL"
    assert "PENDING_ORDER_EXISTS" in result.violation_codes


def test_real_risk_guard_blocks_liquidity_limit_exceeded():
    result = evaluate_with_real_guard(
        market_overrides={"avg_trading_value_20d": 50_000_000.0},
    )

    assert result.status == "FAIL"
    assert "ORDER_VALUE_LIQUIDITY_EXCEEDED" in result.violation_codes


def test_risk_audit_event_does_not_expose_account_or_token_plaintext():
    ctx = base_context(
        account_overrides={
            "account_no": "DUMMY_ACCOUNT_NO",
            "token": "DUMMY_BEARER_TOKEN",
            "api_key": "DUMMY_OPENROUTER_KEY",
        }
    )
    result = RiskGuard(policy=RiskPolicy()).evaluate(
        RiskGuardInput(
            symbol=ctx.symbol,
            trading_mode=ctx.trading_mode,
            candidate_order=valid_order(order_value=3_000_000.0),
            qwen_decision={"decision": "BUY"},
            portfolio_snapshot=ctx.portfolio_snapshot,
            account_snapshot=ctx.account_snapshot,
            market_snapshot=ctx.market_snapshot,
            run_id=ctx.run_id,
            strategy_id=ctx.strategy_id,
        )
    )

    payload = json.dumps(result.audit_event.model_dump(mode="json"), ensure_ascii=False)
    masked_payload = mask_string(payload)
    assert "DUMMY_ACCOUNT_NO" not in masked_payload
    assert "DUMMY_BEARER_TOKEN" not in masked_payload
    assert "DUMMY_OPENROUTER_KEY" not in masked_payload
