import json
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


def pipeline_context(mode: str) -> TradingPipelineContext:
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
        run_id="run-p3-03-hardening",
        strategy_id="strategy-p3-03-hardening",
    )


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


class PipelineTracker:
    def __init__(self, qwen_result: Any):
        self.calls: list[str] = []
        self.qwen_result = qwen_result
        self.validator = fixed_validator()
        self.candidate_decision: dict[str, Any] | None = None

    async def signal(self, context: TradingPipelineContext) -> str:
        self.calls.append("signal")
        return "BUY"

    async def qwen(self, context: TradingPipelineContext, signal: Any) -> Any:
        self.calls.append("qwen")
        return self.qwen_result

    async def validate(
        self,
        context: TradingPipelineContext,
        raw_decision: Any,
    ) -> AIDecisionValidationResult:
        self.calls.append("validator")
        return self.validator.evaluate(raw_decision, expected_symbol=context.symbol)

    async def candidate(
        self,
        context: TradingPipelineContext,
        decision: dict[str, Any],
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
            "client_order_id": "p3-03-hardening-order",
        }

    async def risk(
        self,
        context: TradingPipelineContext,
        candidate_order: Any,
    ) -> RiskGuardResult:
        self.calls.append("risk")
        return RiskGuardResult.pass_result(
            original_order=candidate_order,
            adjusted_order=candidate_order,
            audit_event=None,
        )

    async def oms(self, context: TradingPipelineContext, order: Any) -> dict[str, Any]:
        self.calls.append("oms")
        return {"order_record": "created"}


async def run_tracker(tracker: PipelineTracker, mode: str):
    return await run_trading_pipeline(
        pipeline_context(mode),
        tracker.signal,
        tracker.qwen,
        tracker.candidate,
        tracker.oms,
        risk_guard_fn=tracker.risk,
        ai_validator_fn=tracker.validate,
    )


@pytest.mark.asyncio
async def test_qwen_json_string_flows_through_validator_to_oms():
    tracker = PipelineTracker(json.dumps(decision_payload()))

    result = await run_tracker(tracker, TradingMode.DRY_RUN)

    assert result.status == "PASS"
    assert result.ai_validation_result.status == "PASS"
    assert tracker.calls == ["signal", "qwen", "validator", "candidate", "risk", "oms"]
    assert tracker.candidate_decision["symbol"] == "005930"


@pytest.mark.asyncio
async def test_malformed_qwen_json_fails_closed_before_candidate_order():
    tracker = PipelineTracker('{"symbol": "005930",')

    result = await run_tracker(tracker, TradingMode.DRY_RUN)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert result.ai_validation_result.status == "FAIL"
    assert result.ai_validation_result.violation_codes == ["MALFORMED_JSON"]
    assert tracker.calls == ["signal", "qwen", "validator"]


def test_json_array_is_rejected_as_invalid_decision_input():
    result = fixed_validator().evaluate("[]")

    assert result.status == "FAIL"
    assert result.violation_codes == ["AI_DECISION_INPUT_INVALID"]


def test_now_provider_makes_expiry_boundary_deterministic():
    validator = fixed_validator()

    expired = validator.evaluate(decision_payload(valid_until=FIXED_NOW.isoformat()))
    future = validator.evaluate(
        decision_payload(valid_until=(FIXED_NOW + timedelta(seconds=1)).isoformat())
    )

    assert expired.status == "FAIL"
    assert expired.violation_codes == ["DECISION_EXPIRED"]
    assert future.status == "PASS"


def test_invalid_now_provider_fails_closed():
    validator = AIDecisionValidator(
        settings=Settings(_env_file=None),
        now_provider=lambda: datetime(2026, 6, 18, 9, 0),
    )

    result = validator.evaluate(decision_payload())

    assert result.status == "FAIL"
    assert result.violation_codes == ["NOW_PROVIDER_INVALID"]


@pytest.mark.parametrize(
    ("payload", "expected_status"),
    [
        (decision_payload(confidence=0.85), "PASS"),
        # P3-03C: BUY low-confidence is now FAIL
        (decision_payload(confidence=0.70), "FAIL"),
        # REDUCE low-confidence is still WARN (capital-preserving decision)
        (decision_payload(decision="REDUCE", confidence=0.55), "WARN"),
        ('{"decision":', "FAIL"),
    ],
)
def test_validator_returns_structured_pass_warn_fail(payload, expected_status):
    result = fixed_validator().evaluate(payload)

    assert isinstance(result, AIDecisionValidationResult)
    assert result.status == expected_status


def test_confidence_threshold_is_decision_specific():
    validator = fixed_validator()

    buy = validator.evaluate(decision_payload(decision="BUY", confidence=0.65))
    exit_decision = validator.evaluate(
        decision_payload(decision="EXIT", confidence=0.65)
    )

    # P3-03C: BUY low-confidence is FAIL, not WARN
    assert buy.status == "FAIL"
    assert buy.violation_codes == ["AI_CONFIDENCE_BELOW_BUY_THRESHOLD"]
    assert exit_decision.status == "PASS"
    assert exit_decision.confidence_threshold == 0.55


@pytest.mark.parametrize(
    ("field", "value", "violation_code"),
    [
        ("reason_codes", ["UNKNOWN_REASON"], "UNREGISTERED_REASON_CODE"),
        ("risk_notes", ["UNKNOWN_RISK"], "UNREGISTERED_RISK_NOTE"),
        (
            "invalidate_if",
            ["UNKNOWN_INVALIDATION"],
            "UNREGISTERED_INVALIDATE_CONDITION",
        ),
    ],
)
def test_each_code_registry_is_enforced(field, value, violation_code):
    result = fixed_validator().evaluate(decision_payload(**{field: value}))

    assert result.status == "FAIL"
    assert result.violation_codes == [violation_code]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        TradingMode.DRY_RUN,
        TradingMode.PAPER_TRADING,
        TradingMode.KIS_VIRTUAL,
    ],
)
async def test_ai_validation_buy_low_confidence_blocks_non_live_modes(mode):
    # P3-03C: BUY low-confidence is FAIL, blocks all modes
    tracker = PipelineTracker(decision_payload(confidence=0.70))

    result = await run_tracker(tracker, mode)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "validator"]


@pytest.mark.asyncio
async def test_ai_validation_buy_low_confidence_blocks_live_approval():
    # P3-03C: BUY low-confidence is FAIL, not WARN/MANUAL_APPROVAL_REQUIRED
    tracker = PipelineTracker(decision_payload(confidence=0.70))

    result = await run_tracker(tracker, TradingMode.LIVE_APPROVAL)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "validator"]


@pytest.mark.asyncio
async def test_ai_validation_buy_low_confidence_blocks_live_auto():
    # P3-03C: BUY low-confidence is FAIL, not just WARN-blocked
    tracker = PipelineTracker(decision_payload(confidence=0.70))

    result = await run_tracker(tracker, TradingMode.LIVE_AUTO)

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "AI_DECISION_VALIDATOR_BLOCKED"
    assert tracker.calls == ["signal", "qwen", "validator"]
