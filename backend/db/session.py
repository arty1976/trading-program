from contextlib import asynccontextmanager
from typing import AsyncGenerator
import logging

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

logger = logging.getLogger(__name__)

try:
    from backend.config import get_settings
    settings = get_settings()
    db_url = getattr(settings, "DATABASE_URL", "sqlite+aiosqlite:///./trading.db")
    db_echo = getattr(settings, "DB_ECHO", False)
except Exception as e:
    logger.warning(f"Failed to load settings, using default DB URL: {e}")
    db_url = "sqlite+aiosqlite:///./trading.db"
    db_echo = False

engine_kwargs = {
    "echo": db_echo,
    "pool_pre_ping": True,
}

if db_url.startswith("sqlite"):
    engine_kwargs["poolclass"] = NullPool
else:
    engine_kwargs["pool_size"] = 5
    engine_kwargs["max_overflow"] = 10

try:
    engine = create_async_engine(db_url, **engine_kwargs)
except Exception as e:
    logger.error(f"Failed to create async engine: {e}")
    raise

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.error(f"Database session error: {e}")
            raise
