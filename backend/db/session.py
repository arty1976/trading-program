import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool, AsyncAdaptedQueuePool
from sqlalchemy.exc import SQLAlchemyError

from backend.config import get_settings
from backend.db.base import Base

logger = logging.getLogger(__name__)

settings = get_settings()

connect_args = {}
poolclass = AsyncAdaptedQueuePool

if settings.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False
    poolclass = NullPool

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    poolclass=poolclass,
    connect_args=connect_args,
    pool_pre_ping=True,
    pool_size=5 if poolclass != NullPool else None,
    max_overflow=10 if poolclass != NullPool else None,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except SQLAlchemyError as e:
            await session.rollback()
            logger.error(f"Database session error: {e}", exc_info=True)
            raise
        except Exception as e:
            await session.rollback()
            logger.error(f"Unexpected error in database session: {e}", exc_info=True)
            raise
        finally:
            await session.close()


async def init_db() -> None:
    pass
