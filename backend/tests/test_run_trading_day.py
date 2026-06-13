from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from backend.ai.validator import AIDecisionValidator
from backend.config import Settings
from backend.data.quality_guard import DataQualityGuard
from backend.execution.order_state_machine import OrderStateMachine
from backend.execution.reconciler import ExecutionReconciler
from backend.risk.guard import RiskGuard
from backend.risk.kill_switch import KillSwitch
from backend.risk.live_gate import OperatorApprovalGate
from backend.run_trading_day import evaluate_order_proposal, run_trading_day

KST = ZoneInfo("Asia/Seoul")


@pytest.fixture
def settings():
    return Settings(_env_file=None)


@pytest.fixture
def runtime(settings):
    return SimpleNamespace(
        risk_guard=RiskGuard(settings=settings),
        ai_validator=AIDecisionValidator(),
        kill_switch=KillSwitch(settings=settings),
        live_gate=OperatorApprovalGate(settings=settings),
        data_quality_guard=DataQualityGuard(),
        order_state_machine=OrderStateMachine(),
        reconciler=ExecutionReconciler(),
    )


@pytest.fixture
def proposal():
    now = datetime.now(KST)
    return {
        "order_intent_id": "intent-1",
        "client_order_id": "client-1",
        "quantity": 10,
        "price": 70_000,
        "market_data": {
            "symbol": "005930",
            "trade_date": now.date().isoformat(),
            "open_price": 69_000,
            "high_price": 71_000,
            "low_price": 68_500,
            "close_price": 70_000,
            "volume": 1_000_000,
        },
        "ai_decision": {
            "symbol": "005930",
            "decision": "BUY",
            "confidence": 0.8,
            "target_weight": 0.05,
            "max_order_value": 1_000_000,
            "valid_until": (now + timedelta(minutes=10)).isoformat(),
            "reason_codes": ["POSITIVE_20D_MOMENTUM"],
            "risk_notes": ["CASH_RATIO_SUFFICIENT"],
            "invalidate_if": ["DATA_QUALITY_FAILURE"],
        },
        "risk_metrics": {
            "daily_pnl_pct": -0.01,
            "monthly_pnl_pct": -0.01,
            "max_drawdown": -0.03,
            "avg_daily_value_20d": 1_000_000_000,
            "current_cash_ratio": 0.20,
            "current_open_positions": 2,
        },
    }


@pytest.mark.asyncio
async def test_run_trading_day_without_proposals_is_explicit_no_trade(
    settings, runtime, tmp_path
):
    result = await run_trading_day(
        settings=settings,
        guard_registry=runtime,
        report_dir=tmp_path,
    )
    assert result["status"] == "NO_TRADE"
    assert result["planned_orders"] == []
    assert result["broker_submission"] is False
    assert (tmp_path / Path(result["report_path"]).name).exists()


@pytest.mark.asyncio
async def test_valid_proposal_passes_all_dry_run_gates(settings, runtime, proposal):
    result = await evaluate_order_proposal(proposal, settings, runtime)
    assert result["status"] == "PLANNED"
    assert result["client_order_id"] == "client-1"


@pytest.mark.asyncio
async def test_bad_market_data_returns_no_trade(settings, runtime, proposal):
    proposal["market_data"]["close_price"] = -1
    result = await evaluate_order_proposal(proposal, settings, runtime)
    assert result["status"] == "NO_TRADE"
    assert result["gate"] == "data_quality"


@pytest.mark.asyncio
async def test_naive_target_date_is_normalized(settings, runtime, tmp_path):
    result = await run_trading_day(
        datetime(2024, 1, 1),
        settings=settings,
        guard_registry=runtime,
        report_dir=tmp_path,
    )
    assert result["trade_date"] == "2024-01-01"


@pytest.mark.asyncio
async def test_missing_runtime_component_fails_closed(settings, runtime, tmp_path):
    runtime.risk_guard = None
    with pytest.raises(RuntimeError, match="risk_guard"):
        await run_trading_day(
            settings=settings,
            guard_registry=runtime,
            report_dir=tmp_path,
        )


@pytest.mark.asyncio
async def test_broker_mode_requires_reconciliation_adapter(runtime, tmp_path):
    settings = Settings(
        _env_file=None,
        TRADING_MODE="kis_virtual",
        KIS_ENV="virtual",
    )
    with pytest.raises(RuntimeError, match="broker adapter"):
        await run_trading_day(
            settings=settings,
            guard_registry=runtime,
            report_dir=tmp_path,
        )


@pytest.mark.asyncio
async def test_ai_order_value_cap_is_enforced(settings, runtime, proposal):
    proposal["quantity"] = 100
    result = await evaluate_order_proposal(proposal, settings, runtime)
    assert result["status"] == "NO_TRADE"
    assert result["gate"] == "ai_decision"
