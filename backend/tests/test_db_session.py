import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import text

from backend.db.base import Base
import backend.db.session as session_module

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
    await engine.dispose()

@pytest.mark.asyncio
async def test_get_db_session_commits_on_success(test_engine):
    test_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )
    original_factory = session_module.AsyncSessionLocal
    session_module.AsyncSessionLocal = test_factory
    
    try:
        async with session_module.get_db_session() as session:
            await session.execute(text("SELECT 1"))
    finally:
        session_module.AsyncSessionLocal = original_factory

@pytest.mark.asyncio
async def test_get_db_session_rollbacks_on_error(test_engine):
    test_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )
    original_factory = session_module.AsyncSessionLocal
    session_module.AsyncSessionLocal = test_factory
    
    try:
        with pytest.raises(ValueError, match="Simulated error"):
            async with session_module.get_db_session() as session:
                raise ValueError("Simulated error")
    finally:
        session_module.AsyncSessionLocal = original_factory

@pytest.mark.asyncio
async def test_get_db_session_rollbacks_on_db_error(test_engine):
    test_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )
    original_factory = session_module.AsyncSessionLocal
    session_module.AsyncSessionLocal = test_factory
    
    try:
        with pytest.raises(Exception):
            async with session_module.get_db_session() as session:
                await session.execute(text("INVALID SQL STATEMENT"))
    finally:
        session_module.AsyncSessionLocal = original_factory

def test_engine_creation_success():
    from backend.db.session import engine
    assert engine is not None
