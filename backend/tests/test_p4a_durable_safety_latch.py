from __future__ import annotations

import hashlib
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.db.base import Base
from backend.db.models.system import SafetyLatch
from backend.db.models.trade import AuditLog
from backend.config import Settings
from backend.execution.oms import OrderManagementSystem
from backend.execution.order_state_machine import OrderStateError
from backend.risk.safety_latch import (
    AuthenticatedSafetyControl,
    DurableSafetyLatchService,
    SafetyLatchAuthenticationError,
    SafetyLatchState,
    SafetyLatchTrippedError,
    SafetyLatchType,
    SafetyLatchUnavailableError,
    authenticate_safety_control,
)
from backend.trading.pipeline import run_trading_pipeline
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")


def test_empty_safety_control_hash_keeps_reset_disabled_without_blocking_startup():
    settings = Settings(_env_file=None, SAFETY_CONTROL_TOKEN_SHA256="")
    assert settings.SAFETY_CONTROL_TOKEN_SHA256 is None


def _session_provider(factory):
    @asynccontextmanager
    async def provider():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    return provider


@pytest.mark.asyncio
async def test_trip_survives_restart_and_reset_requires_authenticated_control(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path / 'latches.db'}"
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    service = DurableSafetyLatchService(_session_provider(factory))

    await service.trip(
        SafetyLatchType.KILL_SWITCH,
        actor="risk-engine",
        reason="Daily loss threshold reached; token=must-not-leak",
    )
    await engine.dispose()

    restarted_engine = create_async_engine(url)
    restarted_factory = async_sessionmaker(
        restarted_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    restarted = DurableSafetyLatchService(_session_provider(restarted_factory))
    with pytest.raises(SafetyLatchTrippedError):
        await restarted.assert_clear()
    with pytest.raises(SafetyLatchAuthenticationError):
        await restarted.reset(
            SafetyLatchType.KILL_SWITCH,
            control=None,
            reason="invalid reset",
        )
    with pytest.raises(SafetyLatchAuthenticationError, match="issued by the authenticator"):
        AuthenticatedSafetyControl(
            operator_name="forged-operator",
            authenticated_at=datetime.now(KST),
        )

    raw_token = "one-time-control-token"
    settings = SimpleNamespace(
        SAFETY_CONTROL_TOKEN_SHA256=hashlib.sha256(raw_token.encode()).hexdigest()
    )
    with pytest.raises(SafetyLatchAuthenticationError):
        authenticate_safety_control(
            operator_name="operator-a",
            raw_token="wrong-token",
            settings=settings,
        )
    control = authenticate_safety_control(
        operator_name="operator-a",
        raw_token=raw_token,
        settings=settings,
    )
    reset = await restarted.reset(
        SafetyLatchType.KILL_SWITCH,
        control=control,
        reason="Incident reviewed and reconciled",
    )
    assert reset.state is SafetyLatchState.NORMAL
    await restarted.assert_clear()

    async with restarted_factory() as session:
        events = list(
            (await session.execute(select(AuditLog).order_by(AuditLog.id))).scalars()
        )
    assert [event.action for event in events] == [
        "SAFETY_LATCH_TRIPPED",
        "SAFETY_LATCH_RESET",
    ]
    assert raw_token not in repr([event.details for event in events])
    assert "must-not-leak" not in repr(events[0].details)
    await restarted_engine.dispose()


@pytest.mark.asyncio
async def test_missing_row_and_database_failure_are_fail_closed(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'missing.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    service = DurableSafetyLatchService(_session_provider(factory))
    async with factory() as session:
        await session.execute(
            delete(SafetyLatch).where(
                SafetyLatch.latch_type == SafetyLatchType.EMERGENCY_STOP.value
            )
        )
        await session.commit()
    with pytest.raises(SafetyLatchUnavailableError, match="incomplete"):
        await service.assert_clear()
    await engine.dispose()

    @asynccontextmanager
    async def unavailable_provider():
        raise RuntimeError("database unavailable")
        yield

    with pytest.raises(SafetyLatchUnavailableError, match="could not be read"):
        await DurableSafetyLatchService(unavailable_provider).assert_clear()


def _context() -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 20),
        trading_mode=TradingMode.DRY_RUN,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-20",
            "open_price": 70000.0,
            "high_price": 71000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 1_000_000,
            "prev_close_price": 70000.0,
        },
        portfolio_snapshot={
            "total_equity": 100_000_000.0,
            "cash": 50_000_000.0,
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
            "market_regime": "risk_on",
        },
        source="KRX",
        run_id="p4a-run",
        strategy_id="p4a-strategy",
    )


def _decision():
    return {
        "symbol": "005930",
        "decision": "BUY",
        "confidence": 0.9,
        "target_weight": 0.01,
        "max_order_value": 1_000_000,
        "valid_until": (datetime.now(KST) + timedelta(minutes=5)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": [],
    }


@pytest.mark.asyncio
async def test_pipeline_db_failure_blocks_without_calling_oms():
    oms = AsyncMock()

    async def unavailable():
        raise SafetyLatchUnavailableError("database unavailable")

    with patch(
        "backend.trading.pipeline.save_audit_event_to_db",
        new_callable=AsyncMock,
        return_value=False,
    ):
        result = await run_trading_pipeline(
            _context(),
            AsyncMock(return_value="BUY"),
            AsyncMock(return_value=_decision()),
            AsyncMock(
                return_value={
                    "symbol": "005930",
                    "side": "BUY",
                    "quantity": 1,
                    "price": 70000.0,
                    "order_value": 70000.0,
                }
            ),
            oms,
            safety_latch_check_fn=unavailable,
        )
    assert result.status == "BLOCKED"
    assert result.blocked_stage == "DURABLE_SAFETY_LATCH"
    oms.assert_not_awaited()


@pytest.mark.asyncio
async def test_oms_checks_latch_before_creating_or_submitting_order():
    service = SimpleNamespace(
        assert_clear=AsyncMock(side_effect=SafetyLatchTrippedError("TRIPPED"))
    )
    state_machine = SimpleNamespace(create_order_persistent=AsyncMock())
    broker = SimpleNamespace(submit_order=AsyncMock())
    oms = OrderManagementSystem(
        state_machine=state_machine,
        broker_adapter=broker,
        safety_latch_service=service,
    )
    with patch(
        "backend.execution.oms.save_audit_event_to_db",
        new_callable=AsyncMock,
        return_value=True,
    ):
        with pytest.raises(OrderStateError, match="tripped or unavailable"):
            await oms.submit_order_intent(
                _context(),
                {
                    "symbol": "005930",
                    "side": "BUY",
                    "quantity": 1,
                    "price": 70000,
                },
            )
    state_machine.create_order_persistent.assert_not_awaited()
    broker.submit_order.assert_not_awaited()
