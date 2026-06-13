import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from backend.db.base import Base
from backend.db import models
from backend.db.session import get_db_session
from unittest.mock import patch
from datetime import datetime, timezone
from decimal import Decimal


@pytest_asyncio.fixture
async def test_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def test_session_factory(test_engine):
    return async_sessionmaker(
        test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@pytest.mark.asyncio
async def test_get_db_session_commit(test_session_factory):
    with patch("backend.db.session.async_session_factory", test_session_factory):
        async with get_db_session() as session:
            order = models.Order(
                order_intent_id="intent_1",
                client_order_id="client_1",
                symbol="005930",
                decision="BUY",
                quantity=10,
                price=Decimal("70000.0000"),
                status="CREATED"
            )
            session.add(order)
        
        async with test_session_factory() as session:
            result = await session.execute(select(models.Order))
            orders = result.scalars().all()
            assert len(orders) == 1
            assert orders[0].client_order_id == "client_1"


@pytest.mark.asyncio
async def test_get_db_session_rollback_on_error(test_session_factory):
    with patch("backend.db.session.async_session_factory", test_session_factory):
        with pytest.raises(ValueError, match="Test error"):
            async with get_db_session() as session:
                order = models.Order(
                    order_intent_id="intent_2",
                    client_order_id="client_2",
                    symbol="005930",
                    decision="BUY",
                    quantity=10,
                    price=Decimal("70000.0000"),
                    status="CREATED"
                )
                session.add(order)
                await session.flush()
                raise ValueError("Test error")
                
        async with test_session_factory() as session:
            result = await session.execute(select(models.Order).where(models.Order.client_order_id == "client_2"))
            orders = result.scalars().all()
            assert len(orders) == 0


@pytest.mark.asyncio
async def test_get_db_session_propagates_connection_error():
    class BadSession:
        async def __aenter__(self):
            raise ConnectionError("DB connection lost")
        async def __aexit__(self, *args):
            pass
        async def commit(self):
            pass
        async def rollback(self):
            pass
        async def close(self):
            pass
            
    def bad_factory():
        return BadSession()
        
    with patch("backend.db.session.async_session_factory", bad_factory):
        with pytest.raises(ConnectionError, match="DB connection lost"):
            async with get_db_session() as session:
                pass


@pytest.mark.asyncio
async def test_market_daily_price_unique_constraint(test_session_factory):
    async with test_session_factory() as session:
        p1 = models.MarketDailyPrice(
            date=datetime.now(timezone.utc),
            symbol="005930",
            open=Decimal("70000"), high=Decimal("71000"), low=Decimal("69000"), close=Decimal("70500"),
            volume=1000
        )
        session.add(p1)
        await session.commit()
        
        p2 = models.MarketDailyPrice(
            date=p1.date,
            symbol="005930",
            open=Decimal("70000"), high=Decimal("71000"), low=Decimal("69000"), close=Decimal("70500"),
            volume=1000
        )
        session.add(p2)
        with pytest.raises(IntegrityError):
            await session.commit()


@pytest.mark.asyncio
async def test_order_client_order_id_unique_constraint(test_session_factory):
    async with test_session_factory() as session:
        o1 = models.Order(
            order_intent_id="intent_1",
            client_order_id="unique_client_1",
            symbol="005930",
            decision="BUY",
            quantity=10,
            price=Decimal("70000"),
            status="CREATED"
        )
        session.add(o1)
        await session.commit()
        
        o2 = models.Order(
            order_intent_id="intent_2",
            client_order_id="unique_client_1",
            symbol="000660",
            decision="SELL",
            quantity=5,
            price=Decimal("100000"),
            status="CREATED"
        )
        session.add(o2)
        with pytest.raises(IntegrityError):
            await session.commit()


def test_base_metadata_contains_core_tables():
    tables = Base.metadata.tables.keys()
    expected_tables = [
        "market_daily_prices",
        "listed_stock_history",
        "stock_factors",
        "stock_futures_daily",
        "index_futures_daily",
        "market_regime",
        "ai_decisions",
        "orders",
        "executions",
        "positions",
        "portfolio_snapshots",
        "risk_events",
        "audit_logs",
        "system_health",
    ]
    for table in expected_tables:
        assert table in tables, f"Table {table} not found in Base metadata"


@pytest.mark.asyncio
async def test_position_tracking_model(test_session_factory):
    async with test_session_factory() as session:
        pos = models.Position(
            symbol="005930",
            quantity=100,
            avg_price=Decimal("70000.5000")
        )
        session.add(pos)
        await session.commit()
        
        result = await session.execute(select(models.Position).where(models.Position.symbol == "005930"))
        saved_pos = result.scalar_one()
        assert saved_pos.quantity == 100
        assert saved_pos.avg_price == Decimal("70000.5000")


@pytest.mark.asyncio
async def test_system_health_model(test_session_factory):
    async with test_session_factory() as session:
        health = models.SystemHealth(
            timestamp=datetime.now(timezone.utc),
            process_status="RUNNING",
            db_status="CONNECTED",
            api_status="HEALTHY",
            details={"latency_ms": 15}
        )
        session.add(health)
        await session.commit()
        
        result = await session.execute(select(models.SystemHealth))
        saved_health = result.scalar_one()
        assert saved_health.process_status == "RUNNING"
        assert saved_health.details["latency_ms"] == 15
