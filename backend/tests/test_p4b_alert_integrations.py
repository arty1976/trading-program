from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update

from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.validator import AIDecisionPayload
from backend.alerts.alert_models import AlertPayload, AlertSeverity, AlertStatus
from backend.alerts.alert_outbox import AlertOutboxService
from backend.config import Settings
from backend.db.models.system import AlertOutbox, SafetyLatch
from backend.db.models.trade import OperatorApproval, Order
from backend.db.session import get_session
from backend.execution.oms import OrderManagementSystem
from backend.execution.order_state_machine import OrderStateError
from backend.execution.reconciler import ExecutionReconciler
from backend.main import _check_alert_subsystem
from backend.risk.risk_result import RiskGuardResult
from backend.risk.safety_latch import DurableSafetyLatchService, SafetyLatchType
from backend.trading.approval_gate import OperatorApprovalGate
from backend.trading.live_auto_gate import LiveAutoReleaseGate
from backend.trading.live_auto_release_manifest import LiveAutoReleaseManifest
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 20, 12, 0, tzinfo=KST)


@pytest_asyncio.fixture(autouse=True)
async def clear_integration_state():
    async with get_session() as session:
        await session.execute(delete(AlertOutbox))
        await session.execute(delete(OperatorApproval))
        await session.execute(delete(Order))
        await session.execute(
            update(SafetyLatch).values(
                state="NORMAL",
                reason=None,
                tripped_at=None,
                tripped_by=None,
            )
        )
    yield


def context(mode: str) -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 20),
        trading_mode=mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-20",
            "open_price": 70000.0,
            "high_price": 71000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 100000,
        },
        portfolio_snapshot={"cash": 10_000_000},
        account_snapshot={},
        market_snapshot={"data_quality_status": "PASS"},
        source="test",
        run_id="p4b-run",
        strategy_id="MOMENTUM",
    )


async def alerts_for(event_type: str):
    async with get_session() as session:
        result = await session.execute(
            select(AlertOutbox).where(AlertOutbox.event_type == event_type)
        )
        return list(result.scalars())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "latch_type", [SafetyLatchType.KILL_SWITCH, SafetyLatchType.EMERGENCY_STOP]
)
async def test_safety_latch_trip_enqueues_critical_alert(latch_type):
    await DurableSafetyLatchService().trip(
        latch_type,
        actor="integration-test",
        reason="offline safety verification",
    )
    records = await alerts_for("SAFETY_LATCH_TRIPPED")
    assert records[-1].severity == AlertSeverity.CRITICAL.value
    assert records[-1].entity_id == latch_type.value


@pytest.mark.asyncio
async def test_operator_approval_requested_enqueues_warning_alert():
    gate = OperatorApprovalGate(polling_interval=0.001, max_wait_seconds=0.01)
    result = await gate.process_approval(
        context(TradingMode.LIVE_APPROVAL),
        {
            "order_intent_id": "P4B_APPROVAL",
            "symbol": "005930",
            "side": "BUY",
            "quantity": 1,
            "price": 70000,
            "valid_until": (datetime.now(KST) + timedelta(seconds=1)).isoformat(),
        },
    )
    assert result.status == "EXPIRED"
    records = await alerts_for("OPERATOR_APPROVAL_REQUESTED")
    assert len(records) == 1
    assert records[0].severity == AlertSeverity.WARNING.value


@pytest.mark.asyncio
async def test_reconciler_mismatch_enqueues_critical_alert():
    adapter = SimpleNamespace(
        get_positions=AsyncMock(
            return_value=[{"symbol": "005930", "quantity": 1, "avg_price": 70000}]
        ),
        get_open_orders=AsyncMock(return_value=[]),
    )
    settings = SimpleNamespace(
        TRADING_MODE="kis_virtual",
        KIS_ENV="virtual",
        LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS=300,
    )
    with patch("backend.config.get_settings", return_value=settings):
        result = await ExecutionReconciler(adapter).reconcile()
    assert result.is_matched is False
    records = await alerts_for("RECONCILIATION_MISMATCH")
    assert len(records) == 1
    assert records[0].details["mismatched_symbol_count"] == 1


@pytest.mark.asyncio
async def test_oms_broker_boundary_block_enqueues_critical_alert():
    oms = OrderManagementSystem()
    with pytest.raises(OrderStateError):
        await oms.submit_order_intent(
            context(TradingMode.LIVE_AUTO),
            {
                "order_intent_id": "P4B_BOUNDARY",
                "symbol": "005930",
                "side": "BUY",
                "quantity": 1,
                "price": 70000,
            },
        )
    records = await alerts_for("BROKER_BOUNDARY_BLOCKED")
    assert len(records) == 1
    assert records[0].severity == AlertSeverity.CRITICAL.value


@pytest.mark.asyncio
async def test_exhausted_critical_alert_blocks_oms_before_order_creation():
    outbox = AlertOutboxService(
        settings=SimpleNamespace(
            TELEGRAM_ALERT_MAX_RETRIES=1,
            TELEGRAM_ALERT_DEDUPE_WINDOW_SECONDS=0,
        )
    )
    record = await outbox.enqueue_alert(
        AlertPayload(
            event_type="DELIVERY_EXHAUSTED",
            severity=AlertSeverity.CRITICAL,
            title="Delivery exhausted",
            message="Critical delivery failed",
            trading_mode="live_auto",
        )
    )
    await outbox.mark_failed(record.alert_id, "transport failed")

    state_machine = SimpleNamespace(create_order_persistent=AsyncMock())
    oms = OrderManagementSystem(state_machine=state_machine)
    with pytest.raises(OrderStateError, match="alert delivery"):
        await oms.submit_order_intent(
            context(TradingMode.LIVE_AUTO),
            {"symbol": "005930", "side": "BUY", "quantity": 1, "price": 70000},
        )
    state_machine.create_order_persistent.assert_not_awaited()


def pass_ai() -> AIDecisionValidationResult:
    decision = AIDecisionPayload(
        symbol="005930",
        decision="BUY",
        confidence=0.90,
        target_weight=0.05,
        max_order_value=1_000_000,
        valid_until=(NOW + timedelta(minutes=10)).isoformat(),
        reason_codes=["POSITIVE_20D_MOMENTUM"],
        risk_notes=["CASH_RATIO_SUFFICIENT"],
        invalidate_if=["DATA_QUALITY_FAILURE"],
    )
    return AIDecisionValidationResult.pass_result(
        validated_decision=decision,
        confidence_threshold=0.75,
    )


def pass_risk() -> RiskGuardResult:
    order = {"symbol": "005930", "quantity": 1, "price": 70000}
    return RiskGuardResult.pass_result(
        original_order=order,
        adjusted_order=order,
        audit_event=None,
    )


@pytest.mark.asyncio
async def test_live_auto_gate_stop_state_enqueues_critical_safe_alert():
    settings = SimpleNamespace(
        TRADING_MODE="live_auto",
        KIS_ENV="real",
        KIS_APP_KEY="configured",
        KIS_APP_SECRET="configured",
        KIS_ACCOUNT_NO="configured",
        KIS_ACCOUNT_PASSWORD="configured",
        LIVE_AUTO_ENABLED=True,
        LIVE_AUTO_REQUIRE_RELEASE_MANIFEST=True,
        LIVE_AUTO_REQUIRE_RECONCILER_CLEAN=True,
        LIVE_AUTO_REQUIRE_NO_PENDING_APPROVALS=True,
        LIVE_AUTO_RELEASE_MANIFEST_PATH="unused",
        LIVE_AUTO_MAX_ORDER_VALUE_KRW=1_000_000,
        LIVE_AUTO_MAX_DAILY_NOTIONAL_KRW=5_000_000,
        LIVE_AUTO_MAX_DAILY_ORDER_COUNT=5,
    )
    manifest = LiveAutoReleaseManifest(
        release_id="P4B_RELEASE",
        status="APPROVED",
        approved_by="operator",
        approved_at=NOW - timedelta(minutes=1),
        valid_until=NOW + timedelta(hours=1),
        strategy_id="MOMENTUM",
        allowed_symbols=["005930"],
        max_order_value_krw=1_000_000,
        max_daily_order_count=5,
        max_daily_notional_krw=5_000_000,
        requires_reconciler_clean=True,
        requires_no_pending_approvals=True,
    )

    async def manifest_loader(_path):
        return manifest

    async def runtime_state(_context):
        return False, True

    async def false_check(_context):
        return False

    async def usage(_context):
        return 0, Decimal("0")

    gate = LiveAutoReleaseGate(
        settings=settings,
        manifest_loader=manifest_loader,
        reconciler_mismatch_checker=false_check,
        pending_approval_checker=false_check,
        runtime_state_checker=runtime_state,
        daily_usage_provider=usage,
        data_quality_status="PASS",
        now_provider=lambda: NOW,
    )
    result = await gate.evaluate(
        context(TradingMode.LIVE_AUTO),
        {"quantity": 1, "price": 70000},
        pass_risk(),
        pass_ai(),
    )
    assert result.is_allowed is False
    records = await alerts_for("LIVE_AUTO_RELEASE_GATE_BLOCKED")
    assert records[0].severity == AlertSeverity.CRITICAL.value
    assert records[0].details == {"violation_codes": ["EMERGENCY_STOP_TRIGGERED"]}


@pytest.mark.asyncio
async def test_selfcheck_alert_check_never_sends_telegram():
    settings = Settings(_env_file=None, TELEGRAM_ALERTS_ENABLED=False)
    with patch(
        "backend.alerts.telegram_transport.TelegramTransport.send_alert",
        new_callable=AsyncMock,
    ) as send:
        await _check_alert_subsystem(settings)
    send.assert_not_awaited()
