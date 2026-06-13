import pytest
import pytest_asyncio
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy import select, inspect

from backend.db.base import Base
from backend.db import models
from backend.db.session import get_db_session, init_db
from backend.db.models import Order


@pytest_asyncio.fixture
async def async_engine():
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
async def patch_session_factory(async_engine, monkeypatch):
    session_factory = async_sessionmaker(
        async_engine, class_=AsyncSession, expire_on_commit=False
    )
    monkeypatch.setattr("backend.db.session.async_session_factory", session_factory)


@pytest.mark.asyncio
async def test_get_db_session_commits_on_success(patch_session_factory, async_engine):
    async with get_db_session() as session:
        order = Order(
            order_intent_id="intent1",
            client_order_id="client1",
            symbol="005930",
            decision="BUY",
            quantity=10,
            price=Decimal("70000.00"),
            status="CREATED",
            created_at=datetime.now(timezone.utc)
        )
        session.add(order)
    
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession)
    async with session_factory() as session:
        result = await session.execute(select(Order).where(Order.client_order_id == "client1"))
        assert result.scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_get_db_session_rollbacks_on_exception(patch_session_factory, async_engine):
    with pytest.raises(ValueError, match="Test error"):
        async with get_db_session() as session:
            order = Order(
                order_intent_id="intent2",
                client_order_id="client2",
                symbol="005930",
                decision="BUY",
                quantity=10,
                price=Decimal("70000.00"),
                status="CREATED",
                created_at=datetime.now(timezone.utc)
            )
            session.add(order)
            await session.flush()
            raise ValueError("Test error")
            
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession)
    async with session_factory() as session:
        result = await session.execute(select(Order).where(Order.client_order_id == "client2"))
        assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_init_db_creates_tables(async_engine, monkeypatch):
    monkeypatch.setattr("backend.db.session.engine", async_engine)
    
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        
    await init_db()
    
    def get_tables(conn):
        inspector = inspect(conn)
        return inspector.get_table_names()
        
    async with async_engine.connect() as conn:
        tables = await conn.run_sync(get_tables)
        
    assert "orders" in tables
    assert "positions" in tables
    assert "market_daily_prices" in tables
    assert "executions" in tables
    assert "ai_decisions" in tables
