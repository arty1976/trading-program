import os
import pytest
from unittest.mock import patch
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from backend.db.base import Base
from backend.db import session as db_session
from backend.db.models import Order

@pytest.fixture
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

@pytest.fixture
def patch_db_session(async_engine):
    session_factory = async_sessionmaker(
        async_engine, class_=AsyncSession, expire_on_commit=False
    )
    with patch.object(db_session, "engine", async_engine), \
         patch.object(db_session, "async_session_factory", session_factory):
        yield

def test_get_database_url_missing_fails_closed():
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("PYTEST_CURRENT_TEST", None)
    env.pop("TESTING", None)
    with patch.dict(os.environ, env, clear=True):
        with pytest.raises(ValueError, match="DATABASE_URL environment variable is not set"):
            db_session.get_database_url()

def test_get_database_url_missing_testing():
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["TESTING"] = "1"
    with patch.dict(os.environ, env, clear=True):
        url = db_session.get_database_url()
        assert url == "sqlite+aiosqlite:///./test.db"

def test_get_database_url_set():
    with patch.dict(os.environ, {"DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test"}):
        url = db_session.get_database_url()
        assert url == "postgresql+asyncpg://test:test@localhost/test"

@pytest.mark.asyncio
async def test_get_db_session_commit(patch_db_session):
    async with db_session.get_db_session() as session:
        order = Order(
            order_intent_id="intent-1",
            client_order_id="client-1",
            symbol="005930",
            decision="BUY",
            quantity=10,
            price=50000,
            status="CREATED"
        )
        session.add(order)
    
    async with db_session.get_db_session() as session:
        result = await session.execute(select(Order).where(Order.client_order_id == "client-1"))
        saved_order = result.scalar_one_or_none()
        assert saved_order is not None
        assert saved_order.symbol == "005930"

@pytest.mark.asyncio
async def test_get_db_session_rollback_on_error(patch_db_session):
    with pytest.raises(ValueError):
        async with db_session.get_db_session() as session:
            order = Order(
                order_intent_id="intent-2",
                client_order_id="client-2",
                symbol="005930",
                decision="BUY",
                quantity=10,
                price=50000,
                status="CREATED"
            )
            session.add(order)
            await session.flush()
            raise ValueError("Simulated error")
            
    async with db_session.get_db_session() as session:
        result = await session.execute(select(Order).where(Order.client_order_id == "client-2"))
        saved_order = result.scalar_one_or_none()
        assert saved_order is None

@pytest.mark.asyncio
async def test_check_db_connection_success(patch_db_session):
    result = await db_session.check_db_connection()
    assert result is True

@pytest.mark.asyncio
async def test_check_db_connection_failure():
    # Use an invalid SQLite path to guarantee connection failure without network calls
    bad_engine = create_async_engine("sqlite+aiosqlite:///./nonexistent_dir_12345/test.db")
    with patch.object(db_session, "engine", bad_engine):
        result = await db_session.check_db_connection()
        assert result is False
    await bad_engine.dispose()
