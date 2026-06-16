"""
Database session and connection management module.
Provides asynchronous engine creation, session factory, and transaction context managers.
Manages connection pools and session lifecycles based on environment variables.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator, Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
    AsyncEngine,
)

from backend.config import get_settings
from backend.logging_utils import get_logger

logger = get_logger(__name__)


def _create_engine() -> AsyncEngine:
    """
    Creates an asynchronous SQLAlchemy engine based on environment settings.
    Configures connection pool parameters for non-SQLite databases.
    """
    settings = get_settings()
    database_url = settings.DATABASE_URL

    engine_kwargs: dict[str, Any] = {
        "echo": False,
        "pool_pre_ping": True,
    }

    if database_url.startswith("sqlite"):
        # SQLite does not support connection pooling in the same way,
        # and requires check_same_thread=False for async usage.
        engine_kwargs["connect_args"] = {"check_same_thread": False}
    else:
        # PostgreSQL and other databases support connection pooling
        engine_kwargs.update({
            "pool_size": 5,
            "max_overflow": 10,
            "pool_recycle": 1800,  # Recycle connections every 30 minutes
            "pool_timeout": 30,    # Timeout after 30 seconds waiting for a connection
        })

    return create_async_engine(database_url, **engine_kwargs)


# Global engine instance
engine: AsyncEngine = _create_engine()

# Global async session factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


def async_session_factory(*args: Any, **kwargs: Any) -> AsyncSession:
    """
    Factory function to create a new AsyncSession.
    Accepts arbitrary arguments to support test overrides and custom bindings.
    """
    return AsyncSessionLocal(*args, **kwargs)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Asynchronous context manager for database sessions.
    Automatically commits on success, rolls back on exception, and closes the session.
    Ensures proper session lifecycle management.
    """
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except SQLAlchemyError as e:
            await session.rollback()
            logger.error(f"Database session error: {e}")
            raise
        except Exception as e:
            await session.rollback()
            logger.error(f"Unexpected error in database session: {e}")
            raise


# Alias for backward compatibility and explicit naming
get_db_session = get_session


async def create_test_schema(target_engine: AsyncEngine | None = None) -> None:
    """
    Creates all tables defined in Base.metadata.
    Used primarily for testing environments.
    """
    from backend.db.base import Base
    import backend.db.models  # noqa: F401

    eng = target_engine or engine
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def init_db() -> None:
    """
    Initializes the database.
    Verifies schema revision using migration guard (fail-closed).
    """
    from backend.db.migration_guard import verify_database_revision
    await verify_database_revision(engine)


async def test_connection() -> bool:
    """
    Tests the database connection asynchronously.
    Returns True if successful, raises an exception otherwise.
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("Database connection test successful.")
        return True
    except Exception as e:
        logger.error(f"Database async connection check failed: {e}")
        raise
