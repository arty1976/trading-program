import pytest
import pytest_asyncio
from unittest.mock import patch
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from backend.db.base import Base
from backend.db.session import get_session as get_db_session
from backend.db.models.portfolio import Position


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
async def db_session_override(async_engine):
    session_factory = async_sessionmaker(
        async_engine, class_=AsyncSession, expire_on_commit=False
    )
    with patch("backend.db.session.AsyncSessionLocal", session_factory):
        yield


@pytest.mark.asyncio
async def test_get_db_session_commit(db_session_override):
    async with get_db_session() as session:
        pos = Position(symbol="005930", quantity=10, avg_price=50000.0)
        session.add(pos)
    
    # Verify committed
    async with get_db_session() as session:
        result = await session.execute(select(Position).where(Position.symbol == "005930"))
        fetched = result.scalar_one_or_none()
        assert fetched is not None
        assert fetched.quantity == 10


@pytest.mark.asyncio
async def test_get_db_session_rollback_on_exception(db_session_override):
    with pytest.raises(ValueError):
        async with get_db_session() as session:
            pos = Position(symbol="000660", quantity=5, avg_price=100000.0)
            session.add(pos)
            await session.flush()
            raise ValueError("Simulated error")
            
    # Verify rolled back
    async with get_db_session() as session:
        result = await session.execute(select(Position).where(Position.symbol == "000660"))
        fetched = result.scalar_one_or_none()
        assert fetched is None
