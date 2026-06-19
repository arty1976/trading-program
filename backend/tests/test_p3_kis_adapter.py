"""
Tests for KIS Virtual Broker Adapter.
Verifies token caching, order submission, pagination, rate limit fail-closed,
and database resolution integrations with OMS.
"""

from __future__ import annotations

import os
import json
import pytest
import pytest_asyncio
import httpx
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, date
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from backend.db.base import Base
from backend.db.models import Order, AuditLog
from backend.config import Settings, settings
from backend.utils.exceptions import APIConnectionError
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode
from backend.orders.order_intent import OrderIntent
from backend.execution import (
    OrderStatus,
    OrderRecord,
    OrderStateMachine,
    OrderStateError,
    OrderManagementSystem,
)
from backend.execution.kis_adapter import KISVirtualAdapter

# Force DATABASE_URL to memory sqlite to avoid ProactorEventLoop issues with postgres during import
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def db_session_ctx():
    """Provides a transactional sqlite in-memory session factory context."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    @asynccontextmanager
    async def get_session():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    # Patch the database session components to force in-memory SQLite DB
    with patch("backend.db.session.engine", engine), \
         patch("backend.db.session.AsyncSessionLocal", session_factory), \
         patch("backend.db.session.async_session_factory", session_factory), \
         patch("backend.logging.audit_events.get_session", get_session), \
         patch("backend.db.session.get_session", get_session):
        yield get_session
    await engine.dispose()


@pytest.fixture
def mock_kis_settings():
    """Provides validated mock settings for KIS Virtual Adapter."""
    values = settings.model_dump()
    values["TRADING_MODE"] = "kis_virtual"
    values["KIS_ENV"] = "virtual"
    values["KIS_APP_KEY"] = "mock_app_key_123"
    values["KIS_APP_SECRET"] = "mock_app_secret_456"
    values["KIS_ACCOUNT_NO"] = "12345678"
    values["KIS_PRODUCT_CODE"] = "01"
    mock_sett = Settings(_env_file=None, **values)
    with patch("backend.config.get_settings", return_value=mock_sett):
        yield mock_sett


@pytest_asyncio.fixture
async def clean_cache_file():
    """Ensures token cache file is clean before and after each test."""
    cache_file = ".kis_token_cache.json"
    if os.path.exists(cache_file):
        try:
            os.remove(cache_file)
        except Exception:
            pass
    yield cache_file
    if os.path.exists(cache_file):
        try:
            os.remove(cache_file)
        except Exception:
            pass


@pytest.mark.asyncio
async def test_get_token_success(mock_kis_settings, clean_cache_file):
    """Test successful token retrieval and cache storage."""
    adapter = KISVirtualAdapter()

    # Mock OAuth response
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "access_token": "mock_access_token_abc123",
        "expires_in": 86400,
        "token_type": "Bearer"
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp) as mock_post:
        # First call should request token from KIS API
        token1 = await adapter.get_token()
        assert token1 == "mock_access_token_abc123"
        mock_post.assert_called_once()

        # Second call should read from local cache file without hitting HTTP API again
        token2 = await adapter.get_token()
        assert token2 == "mock_access_token_abc123"
        mock_post.assert_called_once()


@pytest.mark.asyncio
async def test_submit_order_success(mock_kis_settings, clean_cache_file):
    """Test successful order submission and ID extraction."""
    adapter = KISVirtualAdapter()

    with patch.object(adapter, "get_token", return_value="mock_token"):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "rt_cd": "0",
            "msg1": "주문 접수 완료",
            "output": {
                "ODNO": "000246810",
                "KRX_FWDG_ORD_ORG_NO": "9999"
            }
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp) as mock_post:
            resp = await adapter.submit_order(
                symbol="005930",
                decision="BUY",
                quantity=10,
                price=70000.0,
                client_order_id="c-test-1"
            )
            assert resp["broker_order_id"] == "000246810"
            assert resp["msg"] == "주문 접수 완료"
            mock_post.assert_called_once()


@pytest.mark.asyncio
async def test_submit_order_rate_limit_fail_closed(mock_kis_settings, clean_cache_file):
    """Test KIS rate limit errors trigger fail-closed APIConnectionError."""
    adapter = KISVirtualAdapter()

    with patch.object(adapter, "get_token", return_value="mock_token"):
        # Case 1: HTTP 429 Rate Limit
        mock_resp_429 = MagicMock()
        mock_resp_429.status_code = 429
        mock_resp_429.raise_for_status.side_effect = httpx.HTTPStatusError("429", request=MagicMock(), response=mock_resp_429)

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp_429):
            with pytest.raises(APIConnectionError, match="Rate limit exceeded"):
                await adapter.submit_order("005930", "BUY", 10, 70000.0, "c-1")

        # Case 2: KIS custom message code for rate limits
        mock_resp_custom = MagicMock()
        mock_resp_custom.status_code = 200
        mock_resp_custom.json.return_value = {
            "rt_cd": "1",
            "msg_cd": "EGW00201",
            "msg1": "호출 속도 제한 초과"
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp_custom):
            with pytest.raises(APIConnectionError, match="Rate limit"):
                await adapter.submit_order("005930", "BUY", 10, 70000.0, "c-1")


@pytest.mark.asyncio
async def test_get_positions_pagination(mock_kis_settings, clean_cache_file):
    """Test inquire balance pagination looping logic."""
    adapter = KISVirtualAdapter()

    with patch.object(adapter, "get_token", return_value="mock_token"):
        # First page response (has next page header tr_cont="D")
        resp1 = MagicMock()
        resp1.status_code = 200
        resp1.headers = {"tr_cont": "D"}
        resp1.json.return_value = {
            "rt_cd": "0",
            "ctx_area_fk100": "fk-token-1",
            "ctx_area_nk100": "nk-token-1",
            "output1": [
                {"pdno": "005930", "hldg_qty": "10", "pchs_avg_pric": "70000.0"}
            ]
        }

        # Second page response (end of pagination)
        resp2 = MagicMock()
        resp2.status_code = 200
        resp2.headers = {"tr_cont": ""}
        resp2.json.return_value = {
            "rt_cd": "0",
            "output1": [
                {"pdno": "000660", "hldg_qty": "5", "pchs_avg_pric": "120000.0"}
            ]
        }

        mock_get = AsyncMock()
        mock_get.side_effect = [resp1, resp2]

        with patch("httpx.AsyncClient.get", mock_get):
            positions = await adapter.get_positions()
            assert len(positions) == 2
            assert positions[0]["symbol"] == "005930"
            assert positions[1]["symbol"] == "000660"
            assert mock_get.call_count == 2


@pytest.mark.asyncio
async def test_get_open_orders_with_db_resolution(mock_kis_settings, db_session_ctx, clean_cache_file):
    """Test get_open_orders parses unexecuted KIS orders and resolves client IDs."""
    adapter = KISVirtualAdapter()

    # Pre-populate SQLite memory DB with target order record
    async with db_session_ctx() as session:
        session.add(Order(
            order_intent_id="intent-match",
            client_order_id="c-match-1234",
            symbol="005930",
            decision="BUY",
            quantity=10,
            price=70000,
            status="SUBMITTED",
            broker_order_id="broker-match-id"
        ))
        await session.commit()

    with patch.object(adapter, "get_token", return_value="mock_token"):
        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {"tr_cont": ""}
        resp.json.return_value = {
            "rt_cd": "0",
            "output": [
                # 1. Match in database
                {"odno": "broker-match-id", "rmn_qty": "10", "tot_ccld_qty": "0"},
                # 2. No match in database (fallback to odno)
                {"odno": "broker-untracked-id", "rmn_qty": "5", "tot_ccld_qty": "0"}
            ]
        }

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=resp):
            open_orders = await adapter.get_open_orders()
            assert len(open_orders) == 2

            # broker-match-id resolved to c-match-1234
            assert open_orders[0]["client_order_id"] == "c-match-1234"
            # broker-untracked-id falls back to broker-untracked-id
            assert open_orders[1]["client_order_id"] == "broker-untracked-id"


@pytest.mark.asyncio
async def test_oms_submit_order_intent_with_kis_adapter(mock_kis_settings, db_session_ctx, clean_cache_file):
    """Test OMS submitting an order intent through real KIS Virtual Adapter calls."""
    adapter = KISVirtualAdapter()

    # Mock submit_order to simulate successful external submission
    mock_submit = AsyncMock(return_value={"broker_order_id": "odno-mock-999", "msg": "SUCCESS"})

    with patch.object(adapter, "submit_order", mock_submit):
        sm = OrderStateMachine()
        # Inject adapter to OMS
        oms = OrderManagementSystem(state_machine=sm, broker_adapter=adapter)

        context = TradingPipelineContext(
            symbol="005930",
            trade_date=date(2026, 6, 19),
            trading_mode=TradingMode.KIS_VIRTUAL,
            portfolio_snapshot={"cash": 10000000, "total_equity": 10000000},
            account_snapshot={},
            market_snapshot={},
            market_data={"close_price": 70000.0},
            source="test",
            run_id="run-test",
            strategy_id="MOMENTUM",
        )

        intent = OrderIntent(
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000,
            notional_value=700000,
            order_value=700000,
            target_weight=0.1,
            max_order_value=1000000,
            order_reason="AI buy signal",
            run_id="run-test",
            strategy_id="MOMENTUM",
        )

        with patch("backend.db.session.get_session", db_session_ctx):
            record = await oms.submit_order_intent(context, intent)
            assert record.status == OrderStatus.SUBMITTED
            assert record.broker_order_id == "odno-mock-999"
            mock_submit.assert_called_once()

            # Ensure the broker_order_id is also persistent in SQLite DB
            async with db_session_ctx() as session:
                db_ord = await session.scalar(select(Order).where(Order.client_order_id == record.client_order_id))
                assert db_ord is not None
                assert db_ord.broker_order_id == "odno-mock-999"
                assert db_ord.status == "SUBMITTED"
