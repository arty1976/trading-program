import os
import logging
from contextlib import asynccontextmanager
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import StaticPool

try:
    from backend.utils.exceptions import ConfigurationError, TradingSystemError
except ImportError:
    class TradingSystemError(Exception): pass
    class ConfigurationError(TradingSystemError): pass

logger = logging.getLogger(__name__)

_engine = None
_AsyncSessionLocal = None

def _get_db_url() -> str:
    try:
        from backend.config import get_settings
        settings = get_settings()
        url = getattr(settings, "DATABASE_URL", None)
        if url:
            return url
    except Exception:
        pass
    
    url = os.environ.get("DATABASE_URL")
    if not url:
        return "sqlite+aiosqlite:///./db/trading.db"
    return url

def get_async_engine():
    global _engine
    if _engine is None:
        db_url = _get_db_url()
        if not db_url:
            raise ConfigurationError("DATABASE_URL is not configured.")
        
        if db_url.startswith("sqlite://") and "+aiosqlite" not in db_url:
            db_url = db_url.replace("sqlite://", "sqlite+aiosqlite://", 1)
        elif db_url.startswith("postgresql://") and "+asyncpg" not in db_url:
            db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)

        connect_args = {}
        pool_kwargs = {
            "pool_pre_ping": True,
            "echo": False,
        }
        
        if "sqlite" in db_url:
            connect_args["check_same_thread"] = False
            pool_kwargs["poolclass"] = StaticPool
        else:
            pool_kwargs["pool_size"] = 5
            pool_kwargs["max_overflow"] = 10
            pool_kwargs["pool_recycle"] = 3600

        try:
            _engine = create_async_engine(
                db_url,
                connect_args=connect_args,
                **pool_kwargs
            )
        except Exception as e:
            logger.error(f"Failed to create async database engine: {e}")
            raise TradingSystemError(f"Database engine creation failed: {e}") from e
    return _engine

def get_async_session_factory():
    global _AsyncSessionLocal
    if _AsyncSessionLocal is None:
        engine = get_async_engine()
        _AsyncSessionLocal = async_sessionmaker(
            engine, class_=AsyncSession, expire_on_commit=False
        )
    return _AsyncSessionLocal

@asynccontextmanager
async def get_db_session():
    session_factory = get_async_session_factory()
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except SQLAlchemyError as e:
            await session.rollback()
            logger.error(f"Database error occurred: {e}")
            raise TradingSystemError(f"Database operation failed: {e}") from e
        except Exception as e:
            await session.rollback()
            logger.error(f"Unexpected error during database session: {e}")
            raise
