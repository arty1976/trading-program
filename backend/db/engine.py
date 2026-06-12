import os
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool

logger = logging.getLogger(__name__)

def get_database_url() -> str:
    try:
        from backend.config import get_settings
        settings = get_settings()
        if hasattr(settings, "DATABASE_URL") and settings.DATABASE_URL:
            return settings.DATABASE_URL
    except Exception:
        pass
    
    url = os.getenv("DATABASE_URL")
    if not url:
        url = "sqlite+aiosqlite:///./local.db"
    return url

def create_db_engine():
    db_url = get_database_url()
    
    pool_size = int(os.getenv("DB_POOL_SIZE", "5"))
    max_overflow = int(os.getenv("DB_MAX_OVERFLOW", "10"))
    pool_timeout = int(os.getenv("DB_POOL_TIMEOUT", "30"))
    
    is_sqlite = db_url.startswith("sqlite")
    
    engine_kwargs = {
        "echo": os.getenv("DB_ECHO", "false").lower() == "true",
    }
    
    if not is_sqlite:
        engine_kwargs.update({
            "pool_size": pool_size,
            "max_overflow": max_overflow,
            "pool_timeout": pool_timeout,
            "pool_pre_ping": True,
        })
    else:
        engine_kwargs["poolclass"] = NullPool

    try:
        engine = create_async_engine(db_url, **engine_kwargs)
        logger.info("Database engine created successfully.")
        return engine
    except Exception as e:
        logger.error(f"Failed to create database engine: {e}")
        raise

engine = create_db_engine()

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.error(f"Database session error: {e}")
            raise
        finally:
            await session.close()
